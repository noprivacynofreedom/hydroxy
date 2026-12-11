//! What the service does while TUN is on: start the core, keep the rules, watch the core, write the snapshot.
//!
//! The core runs with a clean environment, the protected folder as its working folder, and inside a job object
//! that kills it if the service dies. If the core stops, the rules stay and the core is restarted with a growing
//! pause. Nothing here opens a port. The snapshot says "on" only while the core is alive, the adapter is up, the
//! rules are counted in place and (for a local route) the route answers.

use crate::common::*;
use crate::{controller, settings, wfp};
use std::fs::{self, File};
use std::net::{IpAddr, SocketAddr, TcpStream};
use std::os::windows::io::AsRawHandle;
use std::os::windows::process::CommandExt;
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use windows::core::PCWSTR;
use windows::Win32::Foundation::{CloseHandle, HANDLE};
use windows::Win32::NetworkManagement::IpHelper::ConvertInterfaceAliasToLuid;
use windows::Win32::NetworkManagement::Ndis::NET_LUID_LH;
use windows::Win32::System::JobObjects::*;

const PAUSES: [u64; 6] = [1, 2, 4, 8, 15, 30];
const ADAPTER_WAIT: Duration = Duration::from_secs(25);
/// Only the system and administrators may read or change the core's folder: its log and settings name your sites.
pub const CORE_RIGHTS: &str = "O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)";    // owner BA: an administrator cannot hand ownership to SY (error 1307)

struct Job(HANDLE);
impl Drop for Job { fn drop(&mut self) { let _ = unsafe { CloseHandle(self.0) }; } }   // closing it kills the core

fn job_for(child: &Child) -> Result<Job, String> {
    unsafe {
        let job = Job(CreateJobObjectW(None, PCWSTR::null()).map_err(|e| format!("job object: {e}"))?);
        let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        SetInformationJobObject(job.0, JobObjectExtendedLimitInformation, &info as *const _ as *const _,
                                std::mem::size_of_val(&info) as u32).map_err(|e| format!("job limits: {e}"))?;
        AssignProcessToJobObject(job.0, HANDLE(child.as_raw_handle())).map_err(|e| format!("job assign: {e}"))?;
        Ok(job)
    }
}

pub struct Snapshot {
    pub state: &'static str, pub route: String, pub core_pid: u32, pub adapter: bool, pub rules: usize, pub detail: String,
    pub stats: controller::Stats, pub down_rate: f64, pub up_rate: f64, pub controller: &'static str,
}

impl Snapshot {
    pub fn new() -> Snapshot {
        Snapshot { state: "starting", route: String::new(), core_pid: 0, adapter: false, rules: 0, detail: String::new(),
                   stats: controller::Stats::default(), down_rate: 0.0, up_rate: 0.0, controller: "none" }
    }

    /// A file that normal programs may only read. Written next to itself and moved into place, so a reader sees
    /// either the old or the new one. Never holds secrets. The folder must be a plain folder, not a link.
    pub fn write(&self) {
        let plain = fs::symlink_metadata(DATA_DIR).map(|m| m.is_dir() && !m.file_type().is_symlink() && !is_link(&m)).unwrap_or(false);
        if !plain { return; }
        let now = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0);
        let text = serde_json::json!({"version": 1, "time": now, "state": self.state, "route": self.route,
            "core_pid": self.core_pid, "adapter_up": self.adapter, "rules": self.rules, "detail": self.detail,
            "controller": self.controller, "active": self.stats.active, "tcp": self.stats.tcp, "udp": self.stats.udp,
            "down_total": self.stats.down_total, "up_total": self.stats.up_total,
            "down_rate": self.down_rate, "up_rate": self.up_rate});
        let temp = format!("{SNAPSHOT}.tmp");
        let _ = fs::remove_file(&temp);
        if let Ok(mut file) = fs::OpenOptions::new().write(true).create_new(true).open(&temp) {
            use std::io::Write;
            if file.write_all(text.to_string().as_bytes()).is_ok() { drop(file); let _ = fs::rename(&temp, SNAPSHOT); }
        }
    }
}

fn is_link(meta: &fs::Metadata) -> bool {
    use std::os::windows::fs::MetadataExt;
    meta.file_attributes() & 0x400 != 0
}

fn adapter_luid() -> Option<u64> {
    let name: Vec<u16> = settings::DEVICE.encode_utf16().chain(Some(0)).collect();
    let mut luid = NET_LUID_LH::default();
    let code = unsafe { ConvertInterfaceAliasToLuid(PCWSTR(name.as_ptr()), &mut luid) };
    if code.0 == 0 { Some(unsafe { luid.Value }) } else { None }
}

fn plan_for(settings: &settings::Settings, luid: u64) -> wfp::Plan {
    let mut ranges = settings.home_cidrs.clone();
    ranges.extend(["224.0.0.0/4", "255.255.255.255/32", "fe80::/10", "ff00::/8"].map(String::from));
    let mut programs = vec![CORE.to_string()];
    // A program that is not there cannot be allowed by path; it must not stop the blocking from being set up.
    programs.extend(settings.direct_programs.iter().filter(|p| Path::new(p.as_str()).is_file()).cloned());
    wfp::Plan { programs, ranges, adapters: vec![luid], block_dns: true }
}

/// The route's own address, when it is on this PC (the existing SSH tunnel's local port). None otherwise.
fn local_route(settings: &settings::Settings) -> Option<SocketAddr> {
    let server = settings.servers.iter().find(|s| s["name"].as_str() == Some(settings.route.as_str()))?;
    let ip: IpAddr = server["server"].as_str()?.parse().ok()?;
    let port = u16::try_from(server["port"].as_u64()?).ok()?;
    ip.is_loopback().then(|| SocketAddr::new(ip, port))
}

fn answers(address: SocketAddr) -> bool { TcpStream::connect_timeout(&address, Duration::from_millis(1500)).is_ok() }

fn start_core(config: &serde_json::Value) -> Result<Child, String> {
    // Only the system account may open the core's controller pipe, and this service is that account.
    const PIPE_RIGHTS: &str = "D:P(A;;GA;;;SY)";
    let config_path = format!("{CORE_DIR}\\config.json");
    fs::write(&config_path, config.to_string()).map_err(|e| format!("writing the core settings: {e}"))?;
    let log = File::create(format!("{CORE_DIR}\\core.log")).map_err(|e| format!("core log: {e}"))?;
    let windir = std::env::var("SystemRoot").unwrap_or_else(|_| r"C:\Windows".into());
    Command::new(CORE).args(["-d", CORE_DIR, "-f", &config_path]).current_dir(CORE_DIR)
        .env_clear().env("SystemRoot", windir).env("TEMP", CORE_DIR).env("TMP", CORE_DIR)
        .env("LISTEN_NAMEDPIPE_SDDL", PIPE_RIGHTS)
        .stdin(Stdio::null()).stdout(log.try_clone().map_err(|e| e.to_string())?).stderr(log)
        .creation_flags(0x0800_0000)                       // no window
        .spawn().map_err(|e| format!("starting the core: {e}"))
}

/// Looks at the installed files and returns the validated settings. Refuses anything that does not match.
pub fn load() -> Result<settings::Settings, String> {
    let me = std::env::current_exe().map_err(|e| e.to_string())?.to_string_lossy().to_string();
    if sha256_file(&me)? != manifest_hash("hydroxy-tun.exe")? { return Err("this program does not match the installed copy".into()); }
    if sha256_file(CORE)? != manifest_hash("mihomo.exe")? { return Err("the core does not match the installed copy".into()); }
    settings::parse(&read_small(SETTINGS, settings::MAX_BYTES)?)
}

fn pause(stop: &AtomicBool, seconds: u64, snap: &Snapshot) {
    let until = Instant::now() + Duration::from_secs(seconds);
    while Instant::now() < until && !stop.load(Ordering::SeqCst) { snap.write(); std::thread::sleep(Duration::from_millis(500)); }
}

fn finish(child: &mut Child) { let _ = child.kill(); let _ = child.wait(); }

struct Shared<'a> {
    stop: &'a AtomicBool,
    settings: &'a settings::Settings,
    engine: &'a wfp::Engine,
    route: Option<SocketAddr>,
}

/// One run of the core, from start until it stops or something goes wrong. Never leaves a core running behind.
fn once(shared: &Shared, snap: &mut Snapshot, ruled: &mut bool) {
    let stop = shared.stop;
    let waiting = |ruled: bool| if ruled { "core-down" } else { "starting" };
    if let Some(address) = shared.route {
        if !answers(address) {
            snap.state = if *ruled { "route-down" } else { "starting" };
            snap.detail = format!("the route {address} is not answering: start it in Hydroxy");
            snap.write();
            // With no rules yet, starting the tunnel now would only cut the internet. With rules, they already hold.
            if !*ruled { return; }
        }
    }
    let pipe = controller::pipe_name();
    let read_key = |file: &str| fs::read_to_string(format!("{CORE_DIR}\\keys\\{file}")).ok();
    let config = settings::build_config(shared.settings, INSTALL_DIR, &pipe, &read_key);
    let mut child = match start_core(&config) {
        Ok(child) => child,
        Err(error) => { snap.state = "error"; snap.detail = error; return; }
    };
    let job = match job_for(&child) {
        Ok(job) => job,
        Err(error) => { finish(&mut child); snap.state = "error"; snap.detail = error; return; }
    };
    snap.core_pid = child.id();
    let begun = Instant::now();
    let mut luid = None;
    while !stop.load(Ordering::SeqCst) && begun.elapsed() < ADAPTER_WAIT {
        if child.try_wait().ok().flatten().is_some() { break; }
        luid = adapter_luid();
        if luid.is_some() { break; }
        snap.state = waiting(*ruled);
        snap.detail = "waiting for the tunnel adapter".into();
        snap.write();
        std::thread::sleep(Duration::from_millis(400));
    }
    let Some(luid) = luid.filter(|_| child.try_wait().ok().flatten().is_none()) else {
        finish(&mut child);
        drop(job);
        if !stop.load(Ordering::SeqCst) { snap.state = "error"; snap.detail = "the tunnel adapter did not come up (see the core's log)".into(); }
        return;
    };
    match wfp::apply(shared.engine, &plan_for(shared.settings, luid)) {
        Ok(count) => { *ruled = true; snap.rules = count; }
        Err(error) => {                     // never leave a tunnel running without its blocking
            finish(&mut child);
            drop(job);
            snap.state = "error"; snap.detail = format!("blocking could not be set up: {error}");
            return;
        }
    }
    snap.adapter = true;
    let (mut route_ok, mut fault) = (shared.route.map_or(true, answers), None::<String>);
    let (mut last_route, mut last_rules) = (Instant::now(), Instant::now());
    let mut previous: Option<(Instant, controller::Stats)> = None;
    while !stop.load(Ordering::SeqCst) {
        if child.try_wait().ok().flatten().is_some() {
            snap.detail = "the core stopped".into();
            snap.state = "core-down";          // never leave an older "route-down" or "error" standing for a dead core
            break;
        }
        if let Some(address) = shared.route {
            if last_route.elapsed() >= Duration::from_secs(10) { route_ok = answers(address); last_route = Instant::now(); }
        }
        if last_rules.elapsed() >= Duration::from_secs(5) {          // Windows can restart its filtering engine
            last_rules = Instant::now();
            if wfp::count(shared.engine).is_ok_and(|n| n == snap.rules) {
                fault = None;
            } else {
                fault = match adapter_luid().ok_or_else(|| "the tunnel adapter is gone".to_string())
                    .and_then(|l| wfp::apply(shared.engine, &plan_for(shared.settings, l))) {
                    Ok(count) => { snap.rules = count; None }
                    Err(error) => Some(format!("blocking rules went missing and could not be restored: {error}")),
                };
            }
        }
        match controller::stats(&pipe, child.id()) {
            Ok(stats) => {
                let now = Instant::now();
                if let Some((then, old)) = &previous {
                    let seconds = now.duration_since(*then).as_secs_f64().max(0.2);
                    snap.down_rate = stats.down_total.saturating_sub(old.down_total) as f64 / seconds;
                    snap.up_rate = stats.up_total.saturating_sub(old.up_total) as f64 / seconds;
                }
                previous = Some((now, stats.clone()));
                snap.stats = stats;
                snap.controller = "ok";
            }
            Err(_) => { snap.controller = "unreachable"; snap.down_rate = 0.0; snap.up_rate = 0.0; previous = None; }
        }
        match (&fault, route_ok) {
            (Some(text), _) => { snap.state = "error"; snap.detail = text.clone(); }
            (None, false) => { snap.state = "route-down"; snap.detail = format!("the route {} is not answering; everything outside the tunnel stays blocked", shared.route.map(|a| a.to_string()).unwrap_or_default()); }
            (None, true) => { snap.state = "on"; snap.detail.clear(); }
        }
        snap.write();
        std::thread::sleep(Duration::from_millis(1000));
    }
    finish(&mut child);
    drop(job);
}

/// Runs until `stop` is set. Returns the reason when it cannot start at all (nothing has been blocked then).
pub fn run(stop: &AtomicBool) -> Result<(), String> {
    let settings = load()?;
    fs::create_dir_all(CORE_DIR).map_err(|e| format!("core folder: {e}"))?;
    set_folder_rights(CORE_DIR, CORE_RIGHTS)?;
    let engine = wfp::Engine::open(false)?;
    let shared = Shared { stop, settings: &settings, engine: &engine, route: local_route(&settings) };
    let mut snap = Snapshot::new();
    snap.route = settings.route.clone();
    let (mut attempt, mut ruled) = (0usize, false);

    while !stop.load(Ordering::SeqCst) {
        let started = Instant::now();
        once(&shared, &mut snap, &mut ruled);
        snap.core_pid = 0; snap.adapter = false; snap.controller = "none"; snap.down_rate = 0.0; snap.up_rate = 0.0;
        snap.stats = controller::Stats::default();
        if stop.load(Ordering::SeqCst) { break; }
        if snap.state != "error" && snap.state != "route-down" { snap.state = if ruled { "core-down" } else { "starting" }; }
        snap.write();                       // before the pause, so the old state is never repeated
        if started.elapsed() > Duration::from_secs(60) { attempt = 0; }
        pause(stop, PAUSES[attempt.min(PAUSES.len() - 1)], &snap);
        attempt += 1;
    }

    snap.state = "stopping"; snap.core_pid = 0; snap.adapter = false; snap.write();
    match wfp::clear(&engine) {
        Ok(n) => { snap.state = "off"; snap.detail = format!("removed {n} rules"); snap.write(); Ok(()) }
        Err(error) => {
            let text = format!("the blocking rules could not be removed ({error}); run unblock, or restart Windows");
            snap.state = "error"; snap.detail = text.clone(); snap.write();
            Err(text)
        }
    }
}
