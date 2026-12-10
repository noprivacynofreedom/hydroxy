//! The Windows service wrapper. The service manager starts `hydroxy-tun.exe service`.
//!
//! Controls it accepts: stop (only administrators can send it; see the permissions set at install) and
//! interrogate. Every other control number, including 128-255, is ignored and does nothing.

use crate::common::SERVICE_NAME;
use crate::runner;
use std::ffi::c_void;
use std::sync::atomic::{AtomicBool, AtomicIsize, Ordering};
use windows::core::{PCWSTR, PWSTR};
use windows::Win32::System::Services::*;

static STOP: AtomicBool = AtomicBool::new(false);
static STATUS: AtomicIsize = AtomicIsize::new(0);

fn wide(text: &str) -> Vec<u16> { text.encode_utf16().chain(Some(0)).collect() }

fn set_status(state: SERVICE_STATUS_CURRENT_STATE, failed: bool) {
    let handle = SERVICE_STATUS_HANDLE(STATUS.load(Ordering::SeqCst) as *mut c_void);
    let status = SERVICE_STATUS {
        dwServiceType: SERVICE_WIN32_OWN_PROCESS,
        dwCurrentState: state,
        dwControlsAccepted: if state == SERVICE_RUNNING { SERVICE_ACCEPT_STOP } else { 0 },
        dwWin32ExitCode: if failed { 1066 } else { 0 },          // ERROR_SERVICE_SPECIFIC_ERROR
        dwServiceSpecificExitCode: if failed { 1 } else { 0 },
        dwCheckPoint: 0,
        dwWaitHint: if state == SERVICE_START_PENDING || state == SERVICE_STOP_PENDING { 20000 } else { 0 },
    };
    unsafe { let _ = SetServiceStatus(handle, &status); }
}

unsafe extern "system" fn handler(control: u32, _kind: u32, _data: *mut c_void, _context: *mut c_void) -> u32 {
    if control == SERVICE_CONTROL_STOP {
        STOP.store(true, Ordering::SeqCst);
        set_status(SERVICE_STOP_PENDING, false);
    }
    0
}

unsafe extern "system" fn service_main(_argc: u32, _argv: *mut PWSTR) {
    let name = wide(SERVICE_NAME);
    let Ok(handle) = RegisterServiceCtrlHandlerExW(PCWSTR(name.as_ptr()), Some(handler), None) else { return };
    STATUS.store(handle.0 as isize, Ordering::SeqCst);
    set_status(SERVICE_START_PENDING, false);
    // Refuse before anything is blocked: a wrong core or settings file means the service never turns on.
    if let Err(error) = runner::load() {
        let mut snap = runner::Snapshot::new();
        snap.state = "error";
        snap.detail = error;
        snap.write();
        set_status(SERVICE_STOPPED, true);
        return;
    }
    set_status(SERVICE_RUNNING, false);
    let failed = match runner::run(&STOP) {
        Ok(()) => false,
        Err(error) => {
            let mut snap = runner::Snapshot::new();
            snap.state = "error";
            snap.detail = error;
            snap.write();
            true
        }
    };
    set_status(SERVICE_STOPPED, failed);
}

/// Hands this process to the service manager. Returns when the service has stopped.
pub fn dispatch() -> Result<(), String> {
    let mut name = wide(SERVICE_NAME);
    let table = [
        SERVICE_TABLE_ENTRYW { lpServiceName: PWSTR(name.as_mut_ptr()), lpServiceProc: Some(service_main) },
        SERVICE_TABLE_ENTRYW { lpServiceName: PWSTR::null(), lpServiceProc: None },
    ];
    unsafe { StartServiceCtrlDispatcherW(table.as_ptr()) }
        .map_err(|e| format!("this program only runs as a service when the service manager starts it: {e}"))
}
