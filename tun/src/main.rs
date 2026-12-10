//! hydroxy-tun: Hydroxy's own TUN service and the administrator commands that manage it.
//!
//!   hydroxy-tun service                       run by the Windows service manager only
//!   hydroxy-tun install --owner-sid S --core PATH --settings FILE
//!   hydroxy-tun apply --file FILE             check, show the difference, and save new settings
//!   hydroxy-tun stop | uninstall | unblock    TUN off | remove everything | remove only the blocking rules
//!   hydroxy-tun allow-pc                      allow this PC only: stop the service, remove the blocking rules, keep the settings
//!   hydroxy-tun status                        print the snapshot
//!   hydroxy-tun hash                          print this program's SHA-256 (no rights needed)

mod admin;
mod common;
mod controller;
mod runner;
mod service;
mod settings;
mod wfp;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let command = args.first().map(String::as_str).unwrap_or("");
    let interactive = matches!(command, "install" | "apply" | "stop" | "uninstall" | "unblock" | "allow-pc");
    let result = match command {
        "service" => service::dispatch(),
        "install" => admin::install(&args[1..]),
        "apply" => admin::apply(&args[1..]),
        "stop" => admin::stop(),
        "uninstall" => admin::uninstall(),
        "unblock" => admin::unblock(),
        "allow-pc" => admin::allow_pc(),
        "status" => admin::status(),
        "hash" => std::env::current_exe().map_err(|e| e.to_string())
            .and_then(|p| common::sha256_file(&p.to_string_lossy())).map(|h| println!("{h}")),
        _ => Err("usage: hydroxy-tun service | install | apply | stop | uninstall | unblock | allow-pc | status | hash".into()),
    };
    if let Err(error) = &result { eprintln!("hydroxy-tun: {error}"); }
    if interactive && std::io::IsTerminal::is_terminal(&std::io::stdin()) { admin::pause(); }
    std::process::exit(if result.is_ok() { 0 } else { 1 });
}
