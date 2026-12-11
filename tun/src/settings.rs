//! The settings the service accepts, and the core config built from them.
//!
//! Only a fixed list of fields per server type is allowed. Anything else, or anything that could add a part to
//! a rule (commas, `#`, `&`, line breaks), is refused. Servers are IP addresses, never names, so the core never
//! does a lookup outside the route. An SSH server must pin the gateway's host key: without one the core accepts any.
//! A WireGuard server names its key files inside the keys folder; the keys are read only when the core starts, and
//! never appear in the settings file. With a WireGuard route the core carries UDP too (games, QUIC, calls).

use serde_json::{json, Map, Value};
use std::net::IpAddr;

pub const MAX_BYTES: usize = 64 * 1024;
pub const DEVICE: &str = "Hydroxy";
const LOOKUP: &str = "https://1.1.1.1/dns-query";
const ALL_HOME: &[&str] = &["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "224.0.0.0/4",
    "255.255.255.255/32", "fc00::/7", "fe80::/10", "ff00::/8"];

#[derive(Debug, Clone, PartialEq)]
pub struct Settings {
    pub route: String,
    pub servers: Vec<Map<String, Value>>,
    pub direct_programs: Vec<String>,
    pub home_cidrs: Vec<String>,
    pub block_rules: Vec<String>,
}

const BLOCK_KINDS: &[&str] = &["PROCESS-NAME", "DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD", "IP-CIDR"];

/// "KIND,value": one kind from the fixed list, one value with no rule separator in it.
fn block_rule(text: &str) -> Result<(), String> {
    let (kind, value) = text.split_once(',').ok_or_else(|| format!("not a block rule: {text}"))?;
    if !BLOCK_KINDS.contains(&kind) { return Err(format!("block rule kind not allowed: {kind}")); }
    plain(value, "block rule")?;
    if value.contains(char::is_whitespace) { return Err(format!("block rule has a space: {text}")); }
    if kind == "IP-CIDR" { parse_cidr(value)?; }
    Ok(())
}

fn plain(text: &str, what: &str) -> Result<(), String> {
    let bad = text.is_empty() || text.len() > 260
        || text.chars().any(|c| c.is_control() || ",#&".contains(c));
    if bad { Err(format!("{what} is empty, too long or has a character not allowed in a rule")) } else { Ok(()) }
}

fn name_ok(text: &str, what: &str) -> Result<(), String> {
    plain(text, what)?;
    if text.len() > 40 || !text.chars().all(|c| c.is_ascii_alphanumeric() || " -_.".contains(c)) {
        return Err(format!("{what} may only use letters, digits, space, - _ and ."));
    }
    Ok(())
}

fn width(ip: &IpAddr) -> (u128, u8) {
    match ip { IpAddr::V4(a) => (u32::from(*a) as u128, 32), IpAddr::V6(a) => (u128::from(*a), 128) }
}

/// "192.168.0.0/16" -> address and prefix length. Refuses a host part that does not fit the prefix? No: the
/// blocking code masks it, so it is only checked for form.
pub fn parse_cidr(text: &str) -> Result<(IpAddr, u8), String> {
    let (address, bits) = text.split_once('/').ok_or_else(|| format!("not an address range: {text}"))?;
    let ip: IpAddr = address.parse().map_err(|_| format!("not an address range: {text}"))?;
    let bits: u8 = bits.parse().map_err(|_| format!("not an address range: {text}"))?;
    if bits > width(&ip).1 { return Err(format!("not an address range: {text}")); }
    Ok((ip, bits))
}

fn within(inner: &(IpAddr, u8), outer: &(IpAddr, u8)) -> bool {
    let ((a, wa), (n, wn)) = (width(&inner.0), width(&outer.0));
    if wa != wn || inner.1 < outer.1 { return false; }
    outer.1 == 0 || (a >> (wa - outer.1)) == (n >> (wn - outer.1))
}

fn home_range(text: &str) -> Result<(), String> {
    let range = parse_cidr(text)?;
    let ok = ALL_HOME.iter().any(|h| within(&range, &parse_cidr(h).expect("fixed list")));
    if ok { Ok(()) } else { Err(format!("not a home network range: {text}")) }
}

fn object_keys(obj: &Map<String, Value>, allowed: &[&str], what: &str) -> Result<(), String> {
    match obj.keys().find(|k| !allowed.contains(&k.as_str())) {
        Some(key) => Err(format!("{what}: field not allowed: {key}")),
        None => Ok(()),
    }
}

fn text<'a>(obj: &'a Map<String, Value>, key: &str, what: &str) -> Result<&'a str, String> {
    obj.get(key).and_then(Value::as_str).ok_or_else(|| format!("{what}: {key} is missing or not text"))
}

fn port(obj: &Map<String, Value>, what: &str) -> Result<u16, String> {
    obj.get("port").and_then(Value::as_u64).filter(|p| (1..=65535).contains(p)).map(|p| p as u16)
        .ok_or_else(|| format!("{what}: port must be 1 to 65535"))
}

fn key_file(obj: &Map<String, Value>, key: &str, what: &str) -> Result<(), String> {
    let file = text(obj, key, what)?;
    plain(file, "key file")?;
    if file.contains(['\\', '/', ':']) || file.starts_with('.') {
        return Err(format!("{what}: the key file must be a plain file name inside the keys folder"));
    }
    Ok(())
}

fn wg_key(text_value: &str) -> bool {
    text_value.len() == 44 && text_value.ends_with('=')
        && text_value[..43].chars().all(|c| c.is_ascii_alphanumeric() || c == '+' || c == '/')
}

fn check_server(obj: &Map<String, Value>) -> Result<(), String> {
    let name = text(obj, "name", "server")?;
    name_ok(name, "server name")?;
    let what = format!("server {name}");
    let kind = text(obj, "type", &what)?;
    text(obj, "server", &what)?.parse::<IpAddr>().map_err(|_| format!("{what}: the address must be an IP address"))?;
    port(obj, &what)?;
    if let Some(dialer) = obj.get("dialer") { name_ok(dialer.as_str().ok_or("dialer must be text")?, "dialer")?; }
    match kind {
        "socks5" | "http" => object_keys(obj, &["name", "type", "server", "port", "dialer"], &what),
        "ssh" => {
            object_keys(obj, &["name", "type", "server", "port", "dialer", "username", "private_key_file", "host_key"], &what)?;
            name_ok(text(obj, "username", &what)?, "user name")?;
            let file = text(obj, "private_key_file", &what)?;
            plain(file, "key file")?;
            if file.contains(['\\', '/', ':']) || file.starts_with('.') {
                return Err(format!("{what}: the key file must be a plain file name inside Hydroxy's keys folder"));
            }
            let keys = obj.get("host_key").and_then(Value::as_array).filter(|a| !a.is_empty() && a.len() <= 8)
                .ok_or_else(|| format!("{what}: a pinned host key is required (without one any server is accepted)"))?;
            for key in keys {
                let key = key.as_str().filter(|k| k.starts_with("ssh-") || k.starts_with("ecdsa-")).ok_or("host key must be text starting ssh- or ecdsa-")?;
                if key.len() > 1024 || key.chars().any(|c| c.is_control() || c == '"') { return Err("host key has a character not allowed".into()); }
            }
            Ok(())
        }
        "wireguard" => {
            object_keys(obj, &["name", "type", "server", "port", "dialer", "ip", "public_key", "private_key_file",
                               "preshared_key_file", "mtu"], &what)?;
            text(obj, "ip", &what)?.parse::<std::net::Ipv4Addr>()
                .map_err(|_| format!("{what}: ip must be this computer's IPv4 address inside the tunnel"))?;
            if !wg_key(text(obj, "public_key", &what)?) { return Err(format!("{what}: public_key is not a WireGuard key")); }
            key_file(obj, "private_key_file", &what)?;
            if obj.contains_key("preshared_key_file") { key_file(obj, "preshared_key_file", &what)?; }
            if let Some(mtu) = obj.get("mtu") {
                mtu.as_u64().filter(|m| (1280..=1500).contains(m)).ok_or_else(|| format!("{what}: mtu must be 1280 to 1500"))?;
            }
            Ok(())
        }
        other => Err(format!("{what}: server type not supported yet: {other}")),
    }
}

/// Direct programs in a folder that ordinary programs can write to: anything that replaces them also bypasses
/// the blocking. Shown as a warning when settings are applied.
pub fn risky_programs(settings: &Settings) -> Vec<String> {
    let safe = |p: &str| {
        let p = p.to_ascii_lowercase();
        let users_can_write = ["c:\\windows\\temp\\", "c:\\windows\\tasks\\"].iter().any(|folder| p.starts_with(folder));
        !users_can_write && (p.starts_with("c:\\program files\\") || p.starts_with("c:\\windows\\"))
    };
    settings.direct_programs.iter().filter(|p| !safe(p)).cloned().collect()
}

pub fn parse(bytes: &[u8]) -> Result<Settings, String> {
    if bytes.len() > MAX_BYTES { return Err("the settings file is too large".into()); }
    let value: Value = serde_json::from_slice(bytes).map_err(|e| format!("the settings file is not valid: {e}"))?;
    let obj = value.as_object().ok_or("the settings file must be an object")?;
    object_keys(obj, &["version", "route", "servers", "direct_programs", "home_cidrs", "block_rules"], "settings")?;
    if obj.get("version").and_then(Value::as_u64) != Some(1) { return Err("settings version must be 1".into()); }
    let route = text(obj, "route", "settings")?.to_string();
    name_ok(&route, "route")?;

    let listed = obj.get("servers").and_then(Value::as_array).filter(|a| !a.is_empty() && a.len() <= 16)
        .ok_or("servers must be a list of 1 to 16")?;
    let mut servers = Vec::new();
    for item in listed {
        let server = item.as_object().ok_or("every server must be an object")?;
        check_server(server)?;
        servers.push(server.clone());
    }
    let names: Vec<&str> = servers.iter().filter_map(|s| s["name"].as_str()).collect();
    if (0..names.len()).any(|i| names[..i].contains(&names[i])) { return Err("two servers have the same name".into()); }
    if !names.contains(&route.as_str()) { return Err("the route is not one of the servers".into()); }
    for server in &servers {
        if let Some(dialer) = server.get("dialer").and_then(Value::as_str) {
            if !names.contains(&dialer) || dialer == server["name"].as_str().unwrap_or("") {
                return Err(format!("server {}: dialer is not another server", server["name"]));
            }
        }
    }

    let list = |key: &str| -> Result<Vec<String>, String> {
        let mut out = Vec::new();
        for item in obj.get(key).and_then(Value::as_array).ok_or(format!("{key} must be a list"))? {
            out.push(item.as_str().ok_or(format!("{key} must hold text"))?.to_string());
        }
        if out.len() > 32 { return Err(format!("{key} has too many entries")); }
        Ok(out)
    };
    let direct_programs = list("direct_programs")?;
    for path in &direct_programs {
        plain(path, "direct program")?;
        let bytes = path.as_bytes();
        let drive = bytes.len() > 3 && bytes[0].is_ascii_alphabetic() && bytes[1] == b':' && bytes[2] == b'\\';
        if !drive || path.split('\\').any(|part| part == "..") { return Err(format!("not a full program path: {path}")); }
    }
    let home_cidrs = list("home_cidrs")?;
    for range in &home_cidrs { home_range(range)?; }
    let block_rules = if obj.contains_key("block_rules") {
        let mut out = Vec::new();
        for item in obj["block_rules"].as_array().ok_or("block_rules must be a list")? {
            out.push(item.as_str().ok_or("block_rules must hold text")?.to_string());
        }
        if out.len() > 512 { return Err("block_rules has too many entries".into()); }
        out
    } else { Vec::new() };
    for rule in &block_rules { block_rule(rule)?; }
    Ok(Settings { route, servers, direct_programs, home_cidrs, block_rules })
}

/// The core's settings. `dir` is the install folder; the core, key files and config live inside it. `pipe` is the
/// private controller pipe (system account only); there is never a TCP controller. `read_key` gives a WireGuard
/// key file's text (the core needs the key itself, not a path); None leaves the key out and the core refuses it.
pub fn build_config(settings: &Settings, dir: &str, pipe: &str, read_key: &dyn Fn(&str) -> Option<String>) -> Value {
    let core = format!("{dir}\\mihomo.exe");
    let mut proxies = Vec::new();
    for server in &settings.servers {
        let mut proxy = Map::new();
        let wireguard = server.get("type").and_then(Value::as_str) == Some("wireguard");
        for (key, value) in server {
            let file = value.as_str().unwrap_or("");
            match key.as_str() {
                "private_key_file" if wireguard => {
                    if let Some(k) = read_key(file) { proxy.insert("private-key".into(), json!(k.trim())); }
                }
                "preshared_key_file" => {
                    if let Some(k) = read_key(file) { proxy.insert("pre-shared-key".into(), json!(k.trim())); }
                }
                "public_key" => { proxy.insert("public-key".into(), value.clone()); }
                "private_key_file" => { proxy.insert("private-key".into(), json!(format!("{dir}\\core\\keys\\{}", value.as_str().unwrap_or("")))); }
                "host_key" => { proxy.insert("host-key".into(), value.clone()); }
                "dialer" => { proxy.insert("dialer-proxy".into(), value.clone()); }
                other => { proxy.insert(other.into(), value.clone()); }
            }
        }
        if wireguard { proxy.insert("udp".into(), json!(true)); }
        proxies.push(Value::Object(proxy));
    }
    let route_type = settings.servers.iter().find(|s| s["name"].as_str() == Some(settings.route.as_str()))
        .and_then(|s| s["type"].as_str()).unwrap_or("");
    let mut rules: Vec<String> = vec![format!("PROCESS-PATH,{core},DIRECT")];
    // the block list comes before any way out: a blocked app or site is refused, never sent
    rules.extend(settings.block_rules.iter().map(|rule| {
        if rule.starts_with("IP-CIDR,") { format!("{rule},REJECT,no-resolve") } else { format!("{rule},REJECT") }
    }));
    rules.extend(settings.direct_programs.iter().map(|path| format!("PROCESS-PATH,{path},DIRECT")));
    if route_type != "wireguard" {
        rules.push("NETWORK,udp,REJECT".into());     // the proxy-link types do not carry UDP
    }
    rules.push(format!("MATCH,{}", settings.route));
    let lookup = vec![format!("{LOOKUP}#{}", settings.route)];
    json!({
        "mode": "rule", "log-level": "warning", "ipv6": false, "external-controller-pipe": pipe,
        "tun": {"enable": true, "stack": "gvisor", "device": DEVICE, "auto-route": true, "auto-detect-interface": true,
                "strict-route": true, "dns-hijack": ["any:53", "tcp://any:53"], "route-exclude-address": settings.home_cidrs,
                // Without this the core sends ping and traceroute out directly, past the route. It answers them itself.
                "disable-icmp-forwarding": true},
        "dns": {"enable": true, "ipv6": false, "enhanced-mode": "fake-ip", "fake-ip-range": "198.18.0.1/16",
                "default-nameserver": lookup, "nameserver": lookup, "proxy-server-nameserver": lookup},
        "proxies": proxies,
        "rules": rules,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    const DIR: &str = r"C:\Program Files\Hydroxy";
    const PIPE: &str = r"\\.\pipe\hydroxy-tun-test";

    fn sample() -> Value {
        json!({"version": 1, "route": "HOME-WARP",
               "servers": [{"name": "HOME-WARP", "type": "socks5", "server": "127.0.0.1", "port": 1082}],
               "direct_programs": [], "home_cidrs": ["192.168.0.0/16"]})
    }
    fn load(value: &Value) -> Result<Settings, String> { parse(value.to_string().as_bytes()) }
    fn no_keys(_: &str) -> Option<String> { None }
    fn build(settings: &Settings) -> Value { build_config(settings, DIR, PIPE, &no_keys) }

    #[test]
    fn the_tunnel_adapter_and_its_core_settings() {
        let config = build(&load(&sample()).unwrap());
        let tun = &config["tun"];
        assert_eq!((tun["enable"].as_bool(), tun["stack"].as_str(), tun["device"].as_str()), (Some(true), Some("gvisor"), Some("Hydroxy")));
        assert!(tun["auto-route"] == true && tun["strict-route"] == true && tun["auto-detect-interface"] == true);
        assert_eq!(tun["dns-hijack"], json!(["any:53", "tcp://any:53"]));
        assert_eq!(tun["route-exclude-address"], json!(["192.168.0.0/16"]));
        assert_eq!(tun["disable-icmp-forwarding"].as_bool(), Some(true));   // ping must not leave outside the route
    }

    #[test]
    fn nothing_listens() {
        let config = build(&load(&sample()).unwrap());
        for key in ["mixed-port", "port", "socks-port", "redir-port", "tproxy-port", "listeners", "tunnels",
                    "external-controller", "external-controller-unix", "external-controller-tls", "external-ui"] {
            assert!(config.get(key).is_none(), "{key}");
        }
        assert!(config["dns"].get("listen").is_none());
        assert_eq!(config["external-controller-pipe"], json!(PIPE));    // a pipe for the system account, not a port
    }

    #[test]
    fn names_go_only_through_the_route_and_udp_is_refused() {
        let config = build(&load(&sample()).unwrap());
        for key in ["nameserver", "default-nameserver", "proxy-server-nameserver"] {
            assert_eq!(config["dns"][key], json!(["https://1.1.1.1/dns-query#HOME-WARP"]));
        }
        let rules = config["rules"].as_array().unwrap();
        assert_eq!(&rules[rules.len() - 2..], &[json!("NETWORK,udp,REJECT"), json!("MATCH,HOME-WARP")]);
        assert_eq!(rules[0], json!(r"PROCESS-PATH,C:\Program Files\Hydroxy\mihomo.exe,DIRECT"));
    }

    #[test]
    fn direct_programs_come_right_after_the_core() {
        let mut value = sample();
        value["direct_programs"] = json!([r"C:\Apps\game.exe"]);
        let rules = build(&load(&value).unwrap())["rules"].clone();
        assert_eq!(rules[1], json!(r"PROCESS-PATH,C:\Apps\game.exe,DIRECT"));
    }

    #[test]
    fn ssh_with_a_pinned_key_and_a_chain_builds() {
        let mut value = sample();
        value["servers"] = json!([
            {"name": "HOME-DIRECT", "type": "ssh", "server": "192.168.1.5", "port": 22, "username": "homerelay",
             "private_key_file": "homerelay.key", "host_key": ["ssh-ed25519 AAAAC3Nz"]},
            {"name": "HOME-WARP", "type": "socks5", "server": "127.0.0.1", "port": 1081, "dialer": "HOME-DIRECT"}]);
        let config = build(&load(&value).unwrap());
        assert_eq!(config["proxies"][0]["private-key"], json!(r"C:\Program Files\Hydroxy\core\keys\homerelay.key"));
        assert_eq!(config["proxies"][0]["host-key"], json!(["ssh-ed25519 AAAAC3Nz"]));
        assert_eq!(config["proxies"][1]["dialer-proxy"], json!("HOME-DIRECT"));
    }

    const PUB: &str = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";

    fn wireguard() -> Value {
        let mut value = sample();
        value["route"] = json!("Gateway");
        value["servers"] = json!([{"name": "Gateway", "type": "wireguard", "server": "192.168.1.5", "port": 51820,
                                   "ip": "10.10.0.2", "public_key": PUB, "private_key_file": "gateway.key",
                                   "preshared_key_file": "gateway.psk", "mtu": 1280}]);
        value
    }

    #[test]
    fn wireguard_route_reads_its_keys_and_carries_udp() {
        let read = |file: &str| Some(format!("KEY-OF-{file}\n"));
        let config = build_config(&load(&wireguard()).unwrap(), DIR, PIPE, &read);
        let proxy = &config["proxies"][0];
        assert_eq!(proxy["type"], json!("wireguard"));
        assert_eq!(proxy["private-key"], json!("KEY-OF-gateway.key"));
        assert_eq!(proxy["pre-shared-key"], json!("KEY-OF-gateway.psk"));
        assert_eq!(proxy["public-key"], json!(PUB));
        assert_eq!(proxy["udp"], json!(true));
        assert!(proxy.get("private_key_file").is_none() && proxy.get("public_key").is_none());
        let rules = config["rules"].as_array().unwrap();
        assert!(!rules.contains(&json!("NETWORK,udp,REJECT")));
        assert_eq!(rules.last(), Some(&json!("MATCH,Gateway")));
        // no key file: the key is left out (the core then refuses to start) and never replaced by a path
        let config = build(&load(&wireguard()).unwrap());
        assert!(config["proxies"][0].get("private-key").is_none());
    }

    #[test]
    fn the_block_list_comes_right_after_the_core() {
        let mut value = sample();
        value["block_rules"] = json!(["DOMAIN-SUFFIX,telemetry.example", "PROCESS-NAME,spy.exe", "IP-CIDR,203.0.113.0/24"]);
        value["direct_programs"] = json!([r"C:\Apps\game.exe"]);
        let rules = build(&load(&value).unwrap())["rules"].clone();
        assert_eq!(rules[1], json!("DOMAIN-SUFFIX,telemetry.example,REJECT"));
        assert_eq!(rules[2], json!("PROCESS-NAME,spy.exe,REJECT"));
        assert_eq!(rules[3], json!("IP-CIDR,203.0.113.0/24,REJECT,no-resolve"));
        assert_eq!(rules[4], json!(r"PROCESS-PATH,C:\Apps\game.exe,DIRECT"));
        for bad in ["MATCH,x", "DOMAIN,a,DIRECT", "DOMAIN-SUFFIX,a b", "IP-CIDR,nope", "PROCESS-NAME,"] {
            let mut value = sample();
            value["block_rules"] = json!([bad]);
            assert!(load(&value).is_err(), "{bad} should be refused");
        }
    }

    #[test]
    fn bad_wireguard_input_is_refused() {
        let edits: Vec<(&str, Box<dyn Fn(&mut Value)>)> = vec![
            ("key path", Box::new(|v| v["servers"][0]["private_key_file"] = json!("..\\k"))),
            ("no key file", Box::new(|v| { v["servers"][0].as_object_mut().unwrap().remove("private_key_file"); })),
            ("bad public key", Box::new(|v| v["servers"][0]["public_key"] = json!("short"))),
            ("bad ip", Box::new(|v| v["servers"][0]["ip"] = json!("10.10.0.2/32"))),
            ("inline key", Box::new(|v| v["servers"][0]["private_key"] = json!(PUB))),
            ("small mtu", Box::new(|v| v["servers"][0]["mtu"] = json!(576))),
        ];
        assert!(load(&wireguard()).is_ok());
        for (label, edit) in edits {
            let mut value = wireguard();
            edit(&mut value);
            assert!(load(&value).is_err(), "{label} should be refused");
        }
    }

    #[test]
    fn bad_input_is_refused() {
        let edits: Vec<(&str, Box<dyn Fn(&mut Value)>)> = vec![
            ("no pinned key", Box::new(|v| v["servers"][0] = json!({"name": "HOME-WARP", "type": "ssh", "server": "192.168.1.5", "port": 22, "username": "homerelay", "private_key_file": "k", "host_key": []}))),
            ("key path", Box::new(|v| v["servers"][0] = json!({"name": "HOME-WARP", "type": "ssh", "server": "192.168.1.5", "port": 22, "username": "homerelay", "private_key_file": "..\\k", "host_key": ["ssh-ed25519 A"]}))),
            ("server by name", Box::new(|v| v["servers"][0]["server"] = json!("proxy.example"))),
            ("comma in name", Box::new(|v| { v["servers"][0]["name"] = json!("a,b"); v["route"] = json!("a,b"); })),
            ("hash in name", Box::new(|v| { v["servers"][0]["name"] = json!("a#b"); v["route"] = json!("a#b"); })),
            ("extra field", Box::new(|v| v["servers"][0]["password"] = json!("x"))),
            ("extra top field", Box::new(|v| v["listen"] = json!("0.0.0.0"))),
            ("unknown type", Box::new(|v| v["servers"][0]["type"] = json!("vmess"))),
            ("route missing", Box::new(|v| v["route"] = json!("other"))),
            ("dialer missing", Box::new(|v| v["servers"][0]["dialer"] = json!("nobody"))),
            ("wide range", Box::new(|v| v["home_cidrs"] = json!(["0.0.0.0/0"]))),
            ("half the internet", Box::new(|v| v["home_cidrs"] = json!(["0.0.0.0/1"]))),
            ("public range", Box::new(|v| v["home_cidrs"] = json!(["8.8.8.0/24"]))),
            ("v6 wide", Box::new(|v| v["home_cidrs"] = json!(["::/0"]))),
            ("rule delimiter", Box::new(|v| v["direct_programs"] = json!([r"C:\a,DIRECT\x.exe"]))),
            ("relative program", Box::new(|v| v["direct_programs"] = json!(["game.exe"]))),
            ("dotdot program", Box::new(|v| v["direct_programs"] = json!([r"C:\Apps\..\x.exe"]))),
            ("bad port", Box::new(|v| v["servers"][0]["port"] = json!(70000))),
            ("version", Box::new(|v| v["version"] = json!(2))),
        ];
        for (label, edit) in edits {
            let mut value = sample();
            edit(&mut value);
            assert!(load(&value).is_err(), "{label} should be refused");
        }
    }

    #[test]
    fn oversize_and_junk_are_refused() {
        assert!(parse(&vec![b' '; MAX_BYTES + 1]).is_err());
        assert!(parse(b"[]").is_err());
        assert!(parse(b"nonsense").is_err());
    }

    #[test]
    fn home_ranges_nest_correctly() {
        for ok in ["192.168.1.0/24", "10.1.2.3/32", "fe80::/10", "224.0.0.0/4"] { assert!(home_range(ok).is_ok(), "{ok}"); }
        for bad in ["192.168.0.0/15", "11.0.0.0/8", "172.15.0.0/16", "::1/128"] { assert!(home_range(bad).is_err(), "{bad}"); }
    }

    #[test]
    fn programs_in_a_system_folder_users_can_write_to_are_risky() {
        let mut value = sample();
        value["direct_programs"] = json!([r"C:\Program Files\Hydroxy\mihomo.exe", r"C:\Windows\System32\cmd.exe",
            r"C:\Windows\Temp\setup.exe", r"c:\windows\TASKS\job.exe", r"C:\Apps\game.exe"]);
        assert_eq!(risky_programs(&load(&value).unwrap()),
            [r"C:\Windows\Temp\setup.exe", r"c:\windows\TASKS\job.exe", r"C:\Apps\game.exe"]);
    }
}
