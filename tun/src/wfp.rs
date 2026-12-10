//! Hydroxy's blocking rules (Windows Filtering Platform), ported from experiments/tun/e4 (test 4 passed on the
//! owner's PC). Every object carries Hydroxy's own provider ID (the same ID as the older Droxy builds, so their rules are found too), so removal finds all of them and nothing else.
//!
//! Weights inside Hydroxy's sublayer: this PC, DHCP, the core and the tunnel adapter (14) beat the DNS block (13),
//! which beats the home network (12), which beats "block everything else" (1).
//! Rules are not boot-persistent: a restart of Windows clears them.

use crate::settings::parse_cidr;
use std::ffi::c_void;
use std::net::IpAddr;
use std::ptr::{null, null_mut};
use windows::core::{GUID, PCWSTR, PWSTR};
use windows::Win32::Foundation::HANDLE;
use windows::Win32::NetworkManagement::WindowsFilteringPlatform::*;

pub const PROVIDER: GUID = GUID::from_u128(0x7d1b6c52_3a0e_4f7a_9b4e_d20f5a1c8e20);
pub const SUBLAYER: GUID = GUID::from_u128(0x7d1b6c52_3a0e_4f7a_9b4e_d20f5a1c8e21);
const NOT_FOUND: [u32; 3] = [0x8032_0003, 0x8032_0005, 0x8032_0007];   // filter, provider, sublayer

fn check(code: u32, what: &str) -> Result<(), String> {
    if code == 0 { Ok(()) } else { Err(format!("{what} failed with 0x{code:08X}")) }
}

fn wide(text: &str) -> Vec<u16> { text.encode_utf16().chain(Some(0)).collect() }

pub struct Engine(HANDLE);

impl Engine {
    /// `dynamic`: Windows removes everything this session added when the program ends, however it ends.
    pub fn open(dynamic: bool) -> Result<Engine, String> {
        let mut name = wide("Hydroxy");
        let mut session: FWPM_SESSION0 = unsafe { std::mem::zeroed() };
        session.displayData.name = PWSTR(name.as_mut_ptr());
        session.flags = if dynamic { FWPM_SESSION_FLAG_DYNAMIC } else { 0 };
        session.txnWaitTimeoutInMSec = 15000;
        let mut handle = HANDLE::default();
        check(unsafe { FwpmEngineOpen0(PCWSTR::null(), 10, None, Some(&session), &mut handle) }, "opening the filtering engine")?;
        Ok(Engine(handle))
    }
}

impl Drop for Engine {
    fn drop(&mut self) { unsafe { FwpmEngineClose0(self.0) }; }
}

#[derive(Debug, Clone, Default)]
pub struct Plan {
    pub programs: Vec<String>,
    pub ranges: Vec<String>,
    pub adapters: Vec<u64>,
    pub block_dns: bool,
}

/// The IDs of every filter that carries Hydroxy's provider.
fn list_ids(engine: &Engine) -> Result<Vec<u64>, String> {
    let mut ids = Vec::new();
    let mut handle = HANDLE::default();
    check(unsafe { FwpmFilterCreateEnumHandle0(engine.0, None, &mut handle) }, "listing filters")?;
    let listed = (|| -> Result<(), String> {
        loop {
            let mut entries: *mut *mut FWPM_FILTER0 = null_mut();
            let mut count = 0u32;
            check(unsafe { FwpmFilterEnum0(engine.0, handle, 256, &mut entries, &mut count) }, "listing filters")?;
            for i in 0..count as usize {
                let filter = unsafe { &**entries.add(i) };
                if !filter.providerKey.is_null() && unsafe { *filter.providerKey } == PROVIDER { ids.push(filter.filterId); }
            }
            if !entries.is_null() { unsafe { FwpmFreeMemory0(&mut entries as *mut _ as *mut *mut c_void) }; }
            if count < 256 { return Ok(()); }
        }
    })();
    unsafe { FwpmFilterDestroyEnumHandle0(engine.0, handle) };
    listed?;
    Ok(ids)
}

/// How many Hydroxy filters are in place right now (used to notice rules that vanished).
pub fn count(engine: &Engine) -> Result<usize, String> { Ok(list_ids(engine)?.len()) }

/// Removal in ONE change: either every Hydroxy rule goes, or none does.
pub fn clear(engine: &Engine) -> Result<usize, String> {
    check(unsafe { FwpmTransactionBegin0(engine.0, 0) }, "starting the removal")?;
    match remove_all(engine) {
        Ok(n) => { check(unsafe { FwpmTransactionCommit0(engine.0) }, "saving the removal")?; Ok(n) }
        Err(e) => { unsafe { FwpmTransactionAbort0(engine.0) }; Err(e) }
    }
}

/// Deletes every Hydroxy filter, then the sublayer and provider. Returns how many filters it removed.
pub fn remove_all(engine: &Engine) -> Result<usize, String> {
    let ids = list_ids(engine)?;
    let mut removed = 0;
    for id in ids {
        let code = unsafe { FwpmFilterDeleteById0(engine.0, id) };
        if NOT_FOUND.contains(&code) { continue; }
        check(code, "removing a filter")?;
        removed += 1;
    }
    for (code, what) in [(unsafe { FwpmSubLayerDeleteByKey0(engine.0, &SUBLAYER) }, "removing the sublayer"),
                         (unsafe { FwpmProviderDeleteByKey0(engine.0, &PROVIDER) }, "removing the provider")] {
        if !NOT_FOUND.contains(&code) { check(code, what)?; }
    }
    Ok(removed)
}

struct Build<'a> {
    engine: &'a Engine,
    keep: Vec<Box<dyn std::any::Any>>,      // memory the filters point into, alive until the change is saved
    app_ids: Vec<*mut FWP_BYTE_BLOB>,
    added: usize,
}

impl Build<'_> {
    fn hold<T: 'static>(&mut self, item: T) -> *mut T {
        let mut boxed = Box::new(item);
        let pointer: *mut T = &mut *boxed;
        self.keep.push(boxed);
        pointer
    }

    fn add(&mut self, layer: GUID, name: &str, permit: bool, weight: u8, conditions: Vec<FWPM_FILTER_CONDITION0>) -> Result<(), String> {
        let mut label = wide(&format!("Hydroxy: {name}"));
        let mut filter: FWPM_FILTER0 = unsafe { std::mem::zeroed() };
        filter.displayData.name = PWSTR(label.as_mut_ptr());
        filter.providerKey = Box::leak(Box::new(PROVIDER)) as *mut GUID;
        filter.layerKey = layer;
        filter.subLayerKey = SUBLAYER;
        filter.weight.r#type = FWP_UINT8;
        filter.weight.Anonymous.uint8 = weight;
        filter.action.r#type = if permit { FWP_ACTION_PERMIT } else { FWP_ACTION_BLOCK };
        let mut list = conditions;
        if !list.is_empty() {
            filter.numFilterConditions = list.len() as u32;
            filter.filterCondition = list.as_mut_ptr();
        }
        let result = check(unsafe { FwpmFilterAdd0(self.engine.0, &filter, None, None) }, &format!("adding the rule \"{name}\""));
        unsafe { drop(Box::from_raw(filter.providerKey)) };
        result?;
        self.added += 1;
        Ok(())
    }

    fn cond(field: GUID, matching: FWP_MATCH_TYPE, kind: FWP_DATA_TYPE, set: impl FnOnce(&mut FWP_CONDITION_VALUE0_0)) -> FWPM_FILTER_CONDITION0 {
        let mut condition: FWPM_FILTER_CONDITION0 = unsafe { std::mem::zeroed() };
        condition.fieldKey = field;
        condition.matchType = matching;
        condition.conditionValue.r#type = kind;
        set(&mut condition.conditionValue.Anonymous);
        condition
    }

    fn port(field: GUID, port: u16) -> FWPM_FILTER_CONDITION0 {
        Self::cond(field, FWP_MATCH_EQUAL, FWP_UINT16, |v| v.uint16 = port)
    }
}

/// Replaces Hydroxy's rules with exactly `plan`, in ONE change: there is no moment with the old rules gone and the
/// new ones not yet there. Returns the number of rules now in place. Nothing changes if anything fails.
pub fn apply(engine: &Engine, plan: &Plan) -> Result<usize, String> {
    for range in &plan.ranges { parse_cidr(range)?; }
    check(unsafe { FwpmTransactionBegin0(engine.0, 0) }, "starting the change")?;
    let mut build = Build { engine, keep: Vec::new(), app_ids: Vec::new(), added: 0 };
    let result = (|| -> Result<(), String> {
        remove_all(engine)?;
        let mut name = wide("Hydroxy");
        let mut provider: FWPM_PROVIDER0 = unsafe { std::mem::zeroed() };
        provider.providerKey = PROVIDER;
        provider.displayData.name = PWSTR(name.as_mut_ptr());
        check(unsafe { FwpmProviderAdd0(engine.0, &provider, None) }, "adding the provider")?;
        let mut sublayer: FWPM_SUBLAYER0 = unsafe { std::mem::zeroed() };
        sublayer.subLayerKey = SUBLAYER;
        sublayer.displayData.name = PWSTR(name.as_mut_ptr());
        let mut provider_key = PROVIDER;
        sublayer.providerKey = &mut provider_key;
        sublayer.weight = 0xFFFE;
        check(unsafe { FwpmSubLayerAdd0(engine.0, &sublayer, None) }, "adding the sublayer")?;

        // Outbound connections, and inbound ones nobody asked for: both only through the tunnel (or a permit above).
        for layer in [FWPM_LAYER_ALE_AUTH_CONNECT_V4, FWPM_LAYER_ALE_AUTH_CONNECT_V6,
                      FWPM_LAYER_ALE_AUTH_RECV_ACCEPT_V4, FWPM_LAYER_ALE_AUTH_RECV_ACCEPT_V6] {
            let v4 = layer == FWPM_LAYER_ALE_AUTH_CONNECT_V4 || layer == FWPM_LAYER_ALE_AUTH_RECV_ACCEPT_V4;
            build.add(layer, "allow this PC itself", true, 14, vec![
                Build::cond(FWPM_CONDITION_FLAGS, FWP_MATCH_FLAGS_ALL_SET, FWP_UINT32, |v| v.uint32 = FWP_CONDITION_FLAG_IS_LOOPBACK)])?;
            build.add(layer, "allow DHCP", true, 14, vec![
                Build::cond(FWPM_CONDITION_IP_PROTOCOL, FWP_MATCH_EQUAL, FWP_UINT8, |v| v.uint8 = 17),
                Build::port(FWPM_CONDITION_IP_LOCAL_PORT, if v4 { 68 } else { 546 }),
                Build::port(FWPM_CONDITION_IP_REMOTE_PORT, if v4 { 67 } else { 547 })])?;

            for program in &plan.programs {
                let mut app_id: *mut FWP_BYTE_BLOB = null_mut();
                let wide_path = wide(program);
                check(unsafe { FwpmGetAppIdFromFileName0(PCWSTR(wide_path.as_ptr()), &mut app_id) }, &format!("identifying {program}"))?;
                build.app_ids.push(app_id);
                build.add(layer, "allow a program", true, 14, vec![
                    Build::cond(FWPM_CONDITION_ALE_APP_ID, FWP_MATCH_EQUAL, FWP_BYTE_BLOB_TYPE, |v| v.byteBlob = app_id)])?;
            }
            for adapter in &plan.adapters {
                let value = build.hold(*adapter);
                build.add(layer, "allow the tunnel adapter", true, 14, vec![
                    Build::cond(FWPM_CONDITION_IP_LOCAL_INTERFACE, FWP_MATCH_EQUAL, FWP_UINT64, |v| v.uint64 = value)])?;
            }
            if plan.block_dns {
                // Two conditions on the same field mean "either".
                build.add(layer, "no DNS outside the tunnel", false, 13, vec![
                    Build::port(FWPM_CONDITION_IP_REMOTE_PORT, 53), Build::port(FWPM_CONDITION_IP_REMOTE_PORT, 853)])?;
            }
            for range in &plan.ranges {
                let (address, bits) = parse_cidr(range)?;
                let condition = match (address, v4) {
                    (IpAddr::V4(a), true) => {
                        let mask = if bits == 0 { 0 } else { u32::MAX << (32 - bits) };
                        let pair = build.hold(FWP_V4_ADDR_AND_MASK { addr: u32::from(a) & mask, mask });
                        Build::cond(FWPM_CONDITION_IP_REMOTE_ADDRESS, FWP_MATCH_EQUAL, FWP_V4_ADDR_MASK, |v| v.v4AddrMask = pair)
                    }
                    (IpAddr::V6(a), false) => {
                        let pair = build.hold(FWP_V6_ADDR_AND_MASK { addr: a.octets(), prefixLength: bits });
                        Build::cond(FWPM_CONDITION_IP_REMOTE_ADDRESS, FWP_MATCH_EQUAL, FWP_V6_ADDR_MASK, |v| v.v6AddrMask = pair)
                    }
                    _ => continue,
                };
                build.add(layer, &format!("allow {range}"), true, 12, vec![condition])?;
            }
            build.add(layer, "block everything else", false, 1, vec![])?;
        }
        Ok(())
    })();
    for mut id in std::mem::take(&mut build.app_ids) {
        unsafe { FwpmFreeMemory0(&mut id as *mut _ as *mut *mut c_void) };
    }
    match result {
        Ok(()) => { check(unsafe { FwpmTransactionCommit0(engine.0) }, "saving the change")?; Ok(build.added) }
        Err(error) => { unsafe { FwpmTransactionAbort0(engine.0) }; Err(error) }
    }
}

#[allow(dead_code)]
fn _unused(_: *const c_void) { let _ = null::<u8>(); }
