//! Commands the owner runs elevated: install, apply, stop, uninstall, unblock. Each shows what it will do and
//! waits for a typed word. They never run from Hydroxy without the Windows prompt.

use crate::common::*;
use crate::{settings, wfp};
use std::fs;
use std::io::{self, Write};
use std::path::Path;
use windows::core::PCWSTR;
use windows::Win32::Security::Authorization::*;
use windows::Win32::Security::*;
use windows::Win32::System::Services::*;

fn wide(text: &str) -> Vec<u16> { text.encode_utf16().chain(Some(0)).collect() }

fn ask(word: &str) -> bool {
    print!("Type {word} to continue, anything else to stop: ");
    let _ = io::stdout().flush();
    let mut line = String::new();
    io::stdin().read_line(&mut line).is_ok() && line.trim() == word
}

fn need_admin() -> Result<(), String> {
    if is_elevated() { Ok(()) } else { Err("this needs an administrator window".into()) }
}

fn open_manager() -> Result<SC_HANDLE, String> {
    unsafe { OpenSCManagerW(PCWSTR::null(), PCWSTR::null(), SC_MANAGER_ALL_ACCESS) }.map_err(|e| format!("service manager: {e}"))
}

fn named_exists(manager: SC_HANDLE, service: &str) -> bool {
    let name = wide(service);
    match unsafe { OpenServiceW(manager, PCWSTR(name.as_ptr()), SERVICE_QUERY_STATUS) } {
        Ok(handle) => { unsafe { let _ = CloseServiceHandle(handle); } true }
        Err(_) => false,
    }
}

/// The install from before the rename (service droxy-tun and its folders): stopped, deleted and its folders
/// removed. Its blocking rules carry the same provider ID, so the normal clean-up removes them too.
fn remove_legacy() -> Result<bool, String> {
    let manager = open_manager()?;
    let found = named_exists(manager, LEGACY_SERVICE);
    if found {
        let name = wide(LEGACY_SERVICE);
        let handle = unsafe { OpenServiceW(manager, PCWSTR(name.as_ptr()), SERVICE_STOP | SERVICE_QUERY_STATUS | 0x10000) }
            .map_err(|e| format!("the older service: {e}"))?;
        let mut status = SERVICE_STATUS::default();
        unsafe { let _ = ControlService(handle, SERVICE_CONTROL_STOP, &mut status); }
        for _ in 0..60 {
            if unsafe { QueryServiceStatus(handle, &mut status) }.is_ok() && status.dwCurrentState == SERVICE_STOPPED { break; }
            std::thread::sleep(std::time::Duration::from_millis(500));
        }
        unsafe { let _ = DeleteService(handle); let _ = CloseServiceHandle(handle); }
    }
    unsafe { let _ = CloseServiceHandle(manager); }
    let mut any = found;
    for dir in LEGACY_DIRS {
        if Path::new(dir).exists() {
            any = true;
            fs::remove_dir_all(dir).map_err(|e| format!("{dir}: {e} (delete it as an administrator)"))?;
        }
    }
    Ok(any)
}

fn service_exists(manager: SC_HANDLE) -> bool {
    let name = wide(SERVICE_NAME);
    match unsafe { OpenServiceW(manager, PCWSTR(name.as_ptr()), SERVICE_QUERY_STATUS) } {
        Ok(handle) => { unsafe { let _ = CloseServiceHandle(handle); } true }
        Err(_) => false,
    }
}

fn sid_ok(sid: &str) -> bool {
    sid.starts_with("S-1-") && sid.len() < 80 && sid.chars().all(|c| c.is_ascii_digit() || c == '-' || c == 'S')
}

pub fn install(args: &[String]) -> Result<(), String> {
    need_admin()?;
    let option = |name: &str| args.windows(2).find(|w| w[0] == name).map(|w| w[1].clone());
    let owner = option("--owner-sid").filter(|s| sid_ok(s)).ok_or("--owner-sid is missing or not a SID")?;
    let core = option("--core").ok_or("--core is missing")?;
    let proposal = option("--settings").ok_or("--settings is missing")?;
    let me = std::env::current_exe().map_err(|e| e.to_string())?.to_string_lossy().to_string();
    let settings_bytes = read_small(&proposal, settings::MAX_BYTES)?;
    let parsed = settings::parse(&settings_bytes)?;
    let (my_hash, core_hash) = (sha256_file(&me)?, sha256_file(&core)?);

    println!("Hydroxy TUN service: install");
    println!("  this program   {}  {}", &my_hash[..16], me);
    println!("  proxy core     {}  {}", &core_hash[..16], core);
    println!("  settings       route {}, {} server(s), {} direct program(s)", parsed.route, parsed.servers.len(), parsed.direct_programs.len());
    if let Ok(value) = serde_json::from_slice::<serde_json::Value>(&settings_bytes) {
        println!("{}", serde_json::to_string_pretty(&value).unwrap_or_default().lines().map(|l| format!("      {}", l.escape_debug())).collect::<Vec<_>>().join("
"));
    }
    println!("  folder         {INSTALL_DIR} (only administrators and the system can change it)");
    println!("  service        {SERVICE_NAME}, runs as the system account, starts only when started");
    println!("  you may start it and ask its state; only an administrator can stop it");
    println!("  your account  {owner}  (this is who may start it; check it is yours)");
    for path in settings::risky_programs(&parsed) { println!("  WARNING: {path} is in a folder ordinary programs can write to; whatever replaces it also bypasses the blocking"); }
    println!("Compare the first two codes with the ones published with this release.");
    let manager = open_manager()?;
    let legacy = named_exists(manager, LEGACY_SERVICE) || LEGACY_DIRS.iter().any(|d| Path::new(d).exists());
    unsafe { let _ = CloseServiceHandle(manager); }
    if legacy { println!("  older install  Droxy TUN: it is stopped and removed first (its settings are not kept)"); }
    if !ask("INSTALL") { return Err("stopped, nothing changed".into()); }
    if legacy && remove_legacy()? {
        let engine = wfp::Engine::open(false)?;
        println!("older install removed ({} old filters)", wfp::clear(&engine)?);
    }

    let manager = open_manager()?;
    if service_exists(manager) { return Err("the service already exists: run uninstall first".into()); }
    // The data folder is where the service writes as the system account: it must not exist already, because a
    // folder made earlier by an ordinary program would stay theirs (and could be turned into a link).
    if Path::new(DATA_DIR).exists() {
        return Err(format!("{DATA_DIR} already exists. Check what is in it, delete it as an administrator, and run install again"));
    }
    for dir in [INSTALL_DIR, CORE_DIR, DATA_DIR] { fs::create_dir_all(dir).map_err(|e| format!("{dir}: {e}"))?; }
    fs::create_dir_all(format!("{CORE_DIR}\\keys")).map_err(|e| e.to_string())?;
    fs::copy(&me, EXE).map_err(|e| format!("copying the program: {e}"))?;
    fs::copy(&core, CORE).map_err(|e| format!("copying the core: {e}"))?;
    if sha256_file(EXE)? != my_hash || sha256_file(CORE)? != core_hash { return Err("a copy does not match its source".into()); }
    fs::write(SETTINGS, &settings_bytes).map_err(|e| format!("settings: {e}"))?;
    fs::write(MANIFEST, format!("hydroxy-tun.exe {my_hash}\nmihomo.exe {core_hash}\n")).map_err(|e| format!("manifest: {e}"))?;

    set_folder_rights(INSTALL_DIR, "O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)")?;
    set_folder_rights(CORE_DIR, crate::runner::CORE_RIGHTS)?;      // its log and settings name your sites
    set_folder_rights(DATA_DIR, &format!("O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FR;;;{owner})"))?;

    let name = wide(SERVICE_NAME);
    let display = wide("Hydroxy TUN");
    let command = wide(&format!("\"{EXE}\" service"));
    let handle = unsafe {
        CreateServiceW(manager, PCWSTR(name.as_ptr()), PCWSTR(display.as_ptr()), SERVICE_ALL_ACCESS, SERVICE_WIN32_OWN_PROCESS,
                       SERVICE_DEMAND_START, SERVICE_ERROR_NORMAL, PCWSTR(command.as_ptr()), PCWSTR::null(), None,
                       PCWSTR::null(), PCWSTR::null(), PCWSTR::null())
    }.map_err(|e| format!("creating the service: {e}"))?;
    // Rights: system and administrators everything; the owner only status, start, interrogate, user controls
    // and reading these rights. No stop, no change, no delete, no permission change.
    let sddl = format!("D:(A;;CCLCSWRPWPDTLOCRSDRCWDWO;;;SY)(A;;CCLCSWRPWPDTLOCRSDRCWDWO;;;BA)(A;;LCRPLOCRRC;;;{owner})");
    let text = wide(&sddl);
    let result = unsafe {
        let mut descriptor = PSECURITY_DESCRIPTOR::default();
        ConvertStringSecurityDescriptorToSecurityDescriptorW(PCWSTR(text.as_ptr()), SDDL_REVISION_1, &mut descriptor, None)
            .map_err(|e| format!("service permissions text: {e}"))
            .and_then(|_| SetServiceObjectSecurity(handle, DACL_SECURITY_INFORMATION, descriptor).map_err(|e| format!("service permissions: {e}")))
    };
    unsafe { let _ = CloseServiceHandle(handle); let _ = CloseServiceHandle(manager); }
    result?;
    println!("Installed. Nothing is running or blocked yet. Start it from Hydroxy (NIC), or: sc.exe start {SERVICE_NAME}");
    Ok(())
}

pub fn unblock() -> Result<(), String> {
    need_admin()?;
    let engine = wfp::Engine::open(false)?;
    println!("removed {} filters", wfp::clear(&engine)?);
    Ok(())
}

fn control_stop() -> Result<(), String> {
    let manager = open_manager()?;
    let name = wide(SERVICE_NAME);
    let handle = unsafe { OpenServiceW(manager, PCWSTR(name.as_ptr()), SERVICE_STOP | SERVICE_QUERY_STATUS) }
        .map_err(|e| format!("the service is not installed: {e}"))?;
    let mut status = SERVICE_STATUS::default();
    unsafe { let _ = ControlService(handle, SERVICE_CONTROL_STOP, &mut status); }
    for _ in 0..60 {
        if unsafe { QueryServiceStatus(handle, &mut status) }.is_ok() && status.dwCurrentState == SERVICE_STOPPED { break; }
        std::thread::sleep(std::time::Duration::from_millis(500));
    }
    unsafe { let _ = CloseServiceHandle(handle); let _ = CloseServiceHandle(manager); }
    if status.dwCurrentState == SERVICE_STOPPED { Ok(()) } else { Err("the service did not stop in 30 seconds".into()) }
}

/// TUN off: stopping the service removes the rules and stops the core. Needs the administrator prompt.
pub fn stop() -> Result<(), String> {
    need_admin()?;
    control_stop()?;
    // Also when the service had already died: its rules stay in place until someone removes them.
    let engine = wfp::Engine::open(false)?;
    println!("removed {} filters", wfp::clear(&engine)?);
    println!("TUN is off.");
    Ok(())
}

/// Process id of the service, from `sc queryex`. None when it has no process (stopped).
fn service_pid() -> Option<u32> {
    let out = std::process::Command::new("sc.exe").args(["queryex", SERVICE_NAME]).output().ok()?;
    String::from_utf8_lossy(&out.stdout).lines().find_map(|line| {
        let line = line.trim();
        line.strip_prefix("PID").and_then(|rest| rest.split(':').nth(1)).and_then(|v| v.trim().parse::<u32>().ok())
    }).filter(|pid| *pid != 0)
}

/// Allow this PC only: Doxy's blocking rules are removed and the tunnel settings are kept. The service is stopped
/// first, and if it does not stop in time its process is ended, because a running service puts the rules back
/// within 5 seconds (runner.rs). Needs the administrator prompt.
pub fn allow_pc() -> Result<(), String> {
    need_admin()?;
    if let Err(error) = control_stop() {
        println!("the service did not stop cleanly ({error}); ending its process");
        let Some(pid) = service_pid() else {
            return Err("the service did not stop and its process was not found, so it may still be running; blocking may still be on".into());
        };
        let pid_text = pid.to_string();
        let done = std::process::Command::new("taskkill").args(["/F", "/PID", pid_text.as_str()]).status()
            .map_err(|e| format!("taskkill: {e}"))?;
        if !done.success() { return Err(format!("could not end the service process {pid}; blocking is still on")); }
    }
    let engine = wfp::Engine::open(false)?;
    println!("removed {} filters", wfp::clear(&engine)?);
    println!("Hydroxy's blocking rules are removed. This PC can reach the internet directly. TUN stays installed.");
    Ok(())
}

pub fn uninstall() -> Result<(), String> {
    need_admin()?;
    println!("This stops TUN, removes the service (and an older Droxy one), the blocking rules and {INSTALL_DIR} and {DATA_DIR}.");
    if !ask("UNINSTALL") { return Err("stopped, nothing changed".into()); }
    let manager = open_manager()?;
    if service_exists(manager) {
        control_stop()?;
        let name = wide(SERVICE_NAME);
        let handle = unsafe { OpenServiceW(manager, PCWSTR(name.as_ptr()), 0x10000) }.map_err(|e| format!("service: {e}"))?;
        unsafe { let _ = DeleteService(handle); let _ = CloseServiceHandle(handle); }
    }
    unsafe { let _ = CloseServiceHandle(manager); }
    if remove_legacy()? { println!("older Droxy install removed"); }
    unblock()?;
    let mut left = Vec::new();               // keep going past a failure, so one stuck folder does not hide the other
    for dir in [DATA_DIR, INSTALL_DIR] {
        if Path::new(dir).exists() {
            if let Err(e) = fs::remove_dir_all(dir) { left.push(format!("{dir}: {e}")); }
        }
    }
    if !left.is_empty() { return Err(format!("the service and rules are gone, but these could not be deleted (delete them yourself as an administrator): {}", left.join("; "))); }
    println!("Uninstalled.");
    Ok(())
}

/// `--key NAME=PATH`: a WireGuard key file to store as keys\NAME. Only a plain file name, a small file, and only
/// a name the settings use. The key itself is never printed.
fn keys_to_store(args: &[String], parsed: &settings::Settings) -> Result<Vec<(String, Vec<u8>)>, String> {
    let wanted: Vec<&str> = parsed.servers.iter()
        .flat_map(|s| ["private_key_file", "preshared_key_file"].into_iter().filter_map(move |k| s.get(k).and_then(|v| v.as_str())))
        .collect();
    let mut out = Vec::new();
    for pair in args.windows(2).filter(|w| w[0] == "--key") {
        let (name, path) = pair[1].split_once('=').ok_or("--key needs NAME=PATH")?;
        if name.is_empty() || name.len() > 64 || name.starts_with('.')
            || !name.chars().all(|c| c.is_ascii_alphanumeric() || "-_.".contains(c)) {
            return Err(format!("key name not allowed: {name}"));
        }
        if !wanted.contains(&name) { return Err(format!("the settings do not use a key named {name}")); }
        let bytes = read_small(path, 512)?;
        let text = String::from_utf8_lossy(&bytes);
        let key = text.trim();
        let ok = key.len() == 44 && key.ends_with('=') && key[..43].chars().all(|c| c.is_ascii_alphanumeric() || c == '+' || c == '/');
        if !ok { return Err(format!("{name} is not a WireGuard key file")); }
        out.push((name.to_string(), key.as_bytes().to_vec()));
    }
    Ok(out)
}

/// Checks a new settings file, shows what changes, and writes it only after a typed confirmation.
/// The service reads it the next time it starts. WireGuard keys given with --key are stored in the keys folder.
pub fn apply(args: &[String]) -> Result<(), String> {
    need_admin()?;
    let file = args.windows(2).find(|w| w[0] == "--file").map(|w| w[1].clone()).ok_or("--file is missing")?;
    let new = read_small(&file, settings::MAX_BYTES)?;
    let parsed = settings::parse(&new)?;
    let keys = keys_to_store(args, &parsed)?;
    let old = read_small(SETTINGS, settings::MAX_BYTES).ok();
    let pretty = |bytes: &[u8]| serde_json::from_slice::<serde_json::Value>(bytes).and_then(|v| serde_json::to_string_pretty(&v)).unwrap_or_default();
    let (before, after) = (old.as_deref().map(pretty).unwrap_or_default(), pretty(&new));
    println!("Changes to {SETTINGS} (route {}):", parsed.route);
    for path in settings::risky_programs(&parsed) { println!("  WARNING: {path} is in a folder ordinary programs can write to; whatever replaces it also bypasses the blocking"); }
    let (old_lines, new_lines): (Vec<&str>, Vec<&str>) = (before.lines().collect(), after.lines().collect());
    for line in &old_lines { if !new_lines.contains(line) { println!("  - {}", line.escape_debug()); } }
    for line in &new_lines { if !old_lines.contains(line) { println!("  + {}", line.escape_debug()); } }
    if before == after { println!("  (no change)"); }
    for (name, _) in &keys { println!("  key file {name} will be stored in the keys folder (not shown)"); }
    if !ask("APPLY") { return Err("stopped, nothing changed".into()); }
    for (name, key) in &keys {
        fs::create_dir_all(format!("{CORE_DIR}\\keys")).map_err(|e| e.to_string())?;
        fs::write(format!("{CORE_DIR}\\keys\\{name}"), key).map_err(|e| format!("key {name}: {e}"))?;
    }
    let temp = format!("{SETTINGS}.new");
    fs::write(&temp, &new).map_err(|e| e.to_string())?;
    fs::rename(&temp, SETTINGS).map_err(|e| e.to_string())?;
    println!("Saved. It takes effect the next time TUN starts.");
    Ok(())
}

pub fn status() -> Result<(), String> {
    let text = read_small(SNAPSHOT, 8192)?;
    println!("{}", String::from_utf8_lossy(&text));
    Ok(())
}

/// For `admin` commands launched through the Windows prompt, whose window would close at once.
pub fn pause() {
    print!("Press Enter to close this window. ");
    let _ = io::stdout().flush();
    let _ = io::stdin().read_line(&mut String::new());
}
