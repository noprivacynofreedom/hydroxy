//! Fixed locations and small checks shared by the service and the admin tools.

use sha2::{Digest, Sha256};
use std::fs;
use std::io::Read;
use std::os::windows::fs::MetadataExt;
use windows::core::{PCWSTR, PWSTR};
use windows::Win32::Foundation::{CloseHandle, LocalFree, HANDLE, HLOCAL};
use windows::Win32::Security::Authorization::*;
use windows::Win32::Security::*;
use windows::Win32::System::Threading::{GetCurrentProcess, OpenProcessToken};

pub const SERVICE_NAME: &str = "hydroxy-tun";
/// The names before the rename to Hydroxy: an older install is removed by install and uninstall.
pub const LEGACY_SERVICE: &str = "droxy-tun";
pub const LEGACY_DIRS: [&str; 2] = [r"C:\ProgramData\Droxy", r"C:\Program Files\Droxy"];
pub const INSTALL_DIR: &str = r"C:\Program Files\Hydroxy";
pub const DATA_DIR: &str = r"C:\ProgramData\Hydroxy";
pub const EXE: &str = r"C:\Program Files\Hydroxy\hydroxy-tun.exe";
pub const CORE: &str = r"C:\Program Files\Hydroxy\mihomo.exe";
pub const SETTINGS: &str = r"C:\Program Files\Hydroxy\settings.json";
pub const MANIFEST: &str = r"C:\Program Files\Hydroxy\manifest.txt";
pub const CORE_DIR: &str = r"C:\Program Files\Hydroxy\core";
pub const SNAPSHOT: &str = r"C:\ProgramData\Hydroxy\snapshot.json";
const REPARSE: u32 = 0x400;

/// Replaces a folder's owner (when the text has O:) and permissions with `sddl`, and stops it inheriting from
/// the folder above. Follows nothing: the caller has already checked the folder is a plain one.
pub fn set_folder_rights(path: &str, sddl: &str) -> Result<(), String> {
    unsafe {
        let text: Vec<u16> = sddl.encode_utf16().chain(Some(0)).collect();
        let mut descriptor = PSECURITY_DESCRIPTOR::default();
        ConvertStringSecurityDescriptorToSecurityDescriptorW(PCWSTR(text.as_ptr()), SDDL_REVISION_1, &mut descriptor, None)
            .map_err(|e| format!("permissions text: {e}"))?;
        let (mut present, mut defaulted) = (false.into(), false.into());
        let mut acl: *mut ACL = std::ptr::null_mut();
        let mut owner = PSID::default();
        let result = GetSecurityDescriptorDacl(descriptor, &mut present, &mut acl, &mut defaulted)
            .and_then(|_| GetSecurityDescriptorOwner(descriptor, &mut owner, &mut defaulted))
            .map_err(|e| format!("permissions: {e}"))
            .and_then(|_| {
                let mut target: Vec<u16> = path.encode_utf16().chain(Some(0)).collect();
                let mut flags = DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION;
                if !owner.0.is_null() { flags |= OWNER_SECURITY_INFORMATION; }
                let code = SetNamedSecurityInfoW(PWSTR(target.as_mut_ptr()), SE_FILE_OBJECT, flags,
                    if owner.0.is_null() { None } else { Some(owner) }, None, Some(acl), None);
                if code.0 == 0 { Ok(()) } else { Err(format!("setting permissions on {path}: error {}", code.0)) }
            });
        let _ = LocalFree(Some(HLOCAL(descriptor.0)));
        result
    }
}

pub fn hex(bytes: &[u8]) -> String { bytes.iter().map(|b| format!("{b:02X}")).collect() }

/// SHA-256 of a file, read in pieces.
pub fn sha256_file(path: &str) -> Result<String, String> {
    let mut file = fs::File::open(path).map_err(|e| format!("cannot read {path}: {e}"))?;
    let (mut hasher, mut buffer) = (Sha256::new(), vec![0u8; 1 << 16]);
    loop {
        let n = file.read(&mut buffer).map_err(|e| format!("cannot read {path}: {e}"))?;
        if n == 0 { return Ok(hex(&hasher.finalize())); }
        hasher.update(&buffer[..n]);
    }
}

/// Reads a small regular file. Links and anything larger than `limit` are refused.
pub fn read_small(path: &str, limit: usize) -> Result<Vec<u8>, String> {
    let meta = fs::symlink_metadata(path).map_err(|e| format!("cannot read {path}: {e}"))?;
    if !meta.is_file() || meta.file_attributes() & REPARSE != 0 { return Err(format!("{path} is not a plain file")); }
    if meta.len() as usize > limit { return Err(format!("{path} is too large")); }
    fs::read(path).map_err(|e| format!("cannot read {path}: {e}"))
}

pub fn is_elevated() -> bool {
    unsafe {
        let mut token = HANDLE::default();
        if OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut token).is_err() { return false; }
        let mut elevation = TOKEN_ELEVATION::default();
        let mut size = 0u32;
        let ok = GetTokenInformation(token, TokenElevation, Some(&mut elevation as *mut _ as *mut _),
                                     std::mem::size_of::<TOKEN_ELEVATION>() as u32, &mut size).is_ok();
        let _ = CloseHandle(token);
        ok && elevation.TokenIsElevated != 0
    }
}

/// manifest.txt holds "NAME HASH" lines written by the installer; the service checks them at every start.
pub fn manifest_hash(name: &str) -> Result<String, String> {
    let text = String::from_utf8(read_small(MANIFEST, 4096)?).map_err(|_| "manifest is not text".to_string())?;
    text.lines().filter_map(|l| l.split_once(' ')).find(|(n, _)| *n == name).map(|(_, h)| h.trim().to_string())
        .ok_or_else(|| format!("{name} is not in the manifest"))
}

