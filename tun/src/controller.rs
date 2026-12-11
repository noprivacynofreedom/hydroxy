//! Reads the core's connection numbers over its private controller pipe. There is no TCP port: the core's pipe
//! is created with permissions for the system account only (LISTEN_NAMEDPIPE_SDDL), and this service is that
//! account. Only totals and counts are kept; site names and programs never leave the core.

use std::fs::OpenOptions;
use std::os::windows::fs::OpenOptionsExt;
use std::os::windows::io::AsRawHandle;
use std::io::{Read, Write};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::time::Duration;

const LIMIT: usize = 16 * 1024 * 1024;
static IN_FLIGHT: AtomicBool = AtomicBool::new(false);

#[derive(Debug, Default, Clone, PartialEq)]
pub struct Stats { pub active: u64, pub down_total: u64, pub up_total: u64, pub tcp: u64, pub udp: u64 }

/// A random pipe name for this run of the core (128 bits from the system's random source). The permissions keep
/// others out; the random name keeps another program from creating the pipe first.
pub fn pipe_name() -> String {
    use windows::Win32::Security::Cryptography::{BCryptGenRandom, BCRYPT_USE_SYSTEM_PREFERRED_RNG};
    let mut bytes = [0u8; 16];
    // SAFETY: the buffer is valid for its whole length.
    let status = unsafe { BCryptGenRandom(None, &mut bytes, BCRYPT_USE_SYSTEM_PREFERRED_RNG) };
    if status.0 != 0 { // no random source: fall back to time and process id, which the owner check below still guards
        let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
        bytes.copy_from_slice(&now.to_le_bytes());
    }
    let hex: String = bytes.iter().map(|b| format!("{b:02x}")).collect();
    format!(r"\\.\pipe\hydroxy-tun-{hex}")
}

fn header_end(raw: &[u8]) -> Option<usize> { raw.windows(4).position(|w| w == b"\r\n\r\n").map(|i| i + 4) }

fn header<'a>(head: &'a str, name: &str) -> Option<&'a str> {
    head.lines().skip(1).find_map(|l| l.split_once(':').filter(|(k, _)| k.eq_ignore_ascii_case(name)).map(|(_, v)| v.trim()))
}

/// Has the whole answer arrived? Length-marked and chunked answers say so; otherwise the pipe closing does.
fn complete(raw: &[u8]) -> bool {
    let Some(end) = header_end(raw) else { return false };
    let head = String::from_utf8_lossy(&raw[..end]);
    if header(&head, "transfer-encoding").is_some_and(|v| v.eq_ignore_ascii_case("chunked")) {
        return raw.ends_with(b"0\r\n\r\n");
    }
    match header(&head, "content-length").and_then(|v| v.parse::<usize>().ok()) {
        Some(n) => raw.len() - end >= n,
        None => false,
    }
}

fn dechunk(mut body: &[u8]) -> Result<Vec<u8>, String> {
    let mut out = Vec::new();
    loop {
        let line_end = body.windows(2).position(|w| w == b"\r\n").ok_or("bad chunk")?;
        let size = usize::from_str_radix(std::str::from_utf8(&body[..line_end]).map_err(|_| "bad chunk")?.split(';').next().unwrap_or("").trim(), 16)
            .map_err(|_| "bad chunk size")?;
        if !matches!(out.len().checked_add(size), Some(total) if total <= LIMIT) { return Err("the core's answer is too large".into()); }
        body = &body[line_end + 2..];
        if size == 0 { return Ok(out); }
        if size > LIMIT || body.len() < size + 2 { return Err("short chunk".into()); }
        out.extend_from_slice(&body[..size]);
        body = &body[size + 2..];
    }
}

/// The body of a 200 answer.
pub fn decode(raw: &[u8]) -> Result<Vec<u8>, String> {
    let end = header_end(raw).ok_or("no answer headers")?;
    let head = String::from_utf8_lossy(&raw[..end]).to_string();
    if !head.lines().next().unwrap_or("").contains(" 200") { return Err(format!("the core answered: {}", head.lines().next().unwrap_or(""))); }
    let body = &raw[end..];
    if header(&head, "transfer-encoding").is_some_and(|v| v.eq_ignore_ascii_case("chunked")) { dechunk(body) } else { Ok(body.to_vec()) }
}

/// Only the core process we started may answer: the pipe's server must be our child. Opened at "identification"
/// level, so even a wrong server could never act as the system account.
fn fetch(pipe: &str, path: &str, server: u32) -> Result<Vec<u8>, String> {
    const SECURITY_SQOS_PRESENT: u32 = 0x0010_0000;
    const SECURITY_IDENTIFICATION: u32 = 0x0001_0000;
    let mut file = OpenOptions::new().read(true).write(true).security_qos_flags(SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION)
        .open(pipe).map_err(|e| format!("controller pipe: {e}"))?;
    let mut owner = 0u32;
    // SAFETY: the handle is open and owned by `file`; `owner` is a valid output.
    unsafe { windows::Win32::System::Pipes::GetNamedPipeServerProcessId(windows::Win32::Foundation::HANDLE(file.as_raw_handle()), &mut owner) }
        .map_err(|e| format!("controller owner: {e}"))?;
    if owner != server { return Err("the controller pipe is not the core's".into()); }
    file.write_all(format!("GET {path} HTTP/1.1\r\nHost: hydroxy\r\nConnection: close\r\n\r\n").as_bytes()).map_err(|e| format!("controller write: {e}"))?;
    let (mut raw, mut buffer) = (Vec::new(), vec![0u8; 1 << 16]);
    loop {
        let n = file.read(&mut buffer).map_err(|e| format!("controller read: {e}"))?;
        if n == 0 { break; }
        raw.extend_from_slice(&buffer[..n]);
        if raw.len() > LIMIT { return Err("the core's answer is too large".into()); }
        if complete(&raw) { break; }
    }
    decode(&raw)
}

/// GET with a time limit. A stuck core cannot stall the service: the read runs in its own thread, and a new one is
/// not started while an old one is still stuck.
pub fn get(pipe: &str, path: &str, server: u32, limit: Duration) -> Result<Vec<u8>, String> {
    if IN_FLIGHT.swap(true, Ordering::SeqCst) { return Err("the core's controller is not answering".into()); }
    let (tx, rx) = mpsc::channel();
    let (pipe, path) = (pipe.to_string(), path.to_string());
    std::thread::spawn(move || { struct Done; impl Drop for Done { fn drop(&mut self) { IN_FLIGHT.store(false, Ordering::SeqCst); } }
        let _done = Done;
        let _ = tx.send(fetch(&pipe, &path, server)); });
    rx.recv_timeout(limit).unwrap_or_else(|_| Err("the core's controller timed out".into()))
}

pub fn parse_stats(body: &[u8]) -> Result<Stats, String> {
    let value: serde_json::Value = serde_json::from_slice(body).map_err(|e| format!("controller answer: {e}"))?;
    let mut stats = Stats {
        down_total: value["downloadTotal"].as_u64().unwrap_or(0),
        up_total: value["uploadTotal"].as_u64().unwrap_or(0),
        ..Stats::default()
    };
    for connection in value["connections"].as_array().map(Vec::as_slice).unwrap_or(&[]) {
        stats.active += 1;
        match connection["metadata"]["network"].as_str() { Some("tcp") => stats.tcp += 1, Some("udp") => stats.udp += 1, _ => {} }
    }
    Ok(stats)
}

pub fn stats(pipe: &str, server: u32) -> Result<Stats, String> { parse_stats(&get(pipe, "/connections", server, Duration::from_secs(3))?) }

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_length_marked_answer_is_decoded_and_seen_as_complete() {
        let raw = b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello";
        assert!(complete(raw));
        assert!(!complete(&raw[..raw.len() - 1]));
        assert_eq!(decode(raw).unwrap(), b"hello");
    }

    #[test]
    fn a_chunked_answer_is_joined() {
        let raw = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n";
        assert!(complete(raw));
        assert!(!complete(&raw[..raw.len() - 5]));
        assert_eq!(decode(raw).unwrap(), b"abcde");
    }

    #[test]
    fn errors_and_junk_are_refused() {
        assert!(decode(b"HTTP/1.1 401 Unauthorized\r\n\r\nno").is_err());
        assert!(decode(b"nonsense").is_err());
        assert!(decode(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n").is_err());
        assert!(decode(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n9\r\nabc\r\n").is_err());
        assert!(decode(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nffffffffffffffff\r\nxx\r\n").is_err());
        assert!(decode(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nfffffffffffffffe\r\n").is_err());
        assert!(decode(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n1\r\na\r\nffffffffffffffff\r\n").is_err());
    }

    #[test]
    fn only_counts_and_totals_are_kept() {
        let body = br#"{"downloadTotal":1000,"uploadTotal":250,"memory":5,
            "connections":[{"metadata":{"network":"tcp","host":"secret.example"}},{"metadata":{"network":"udp"}},{"metadata":{"network":"tcp"}}]}"#;
        assert_eq!(parse_stats(body).unwrap(), Stats { active: 3, down_total: 1000, up_total: 250, tcp: 2, udp: 1 });
        assert_eq!(parse_stats(br#"{"connections":null}"#).unwrap(), Stats::default());
        assert!(parse_stats(b"[").is_err());
    }

    #[test]
    fn pipe_names_are_local_and_differ() {
        let (a, b) = (pipe_name(), pipe_name());
        assert!(a.starts_with(r"\\.\pipe\hydroxy-tun-"));
        assert_ne!(a, b);
    }
}
