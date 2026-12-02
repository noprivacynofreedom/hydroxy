# TUN service build plan (stage 2 of the approved design)

Spec: [tun-service-design.md](../specs/2026-12-02-tun-service-design.md) (approved 2 December 2026; "build the
service as designed", owner, 2 December 2026). Code: `tun/` (Rust, MSVC toolchain already on this PC).

**Decisions from the tests:** test 1 failed, so everything elevated is native Rust (no .NET, no PowerShell in the
installed product). Test 4 and the tunnel trial passed, so the blocking rules and core settings are ported from
`experiments/tun/` rather than redesigned. Libraries are limited to ones already in the local cargo cache:
`windows` 0.61, `serde_json`, `sha2`. Nothing is downloaded.

## Slices (each ends with something the owner can run)

1. **Settings and config** (`tun/src/settings.rs`): parse and check a settings file (route servers with a fixed
   list of fields per type; SSH needs a pinned host key; no rule delimiters; no wide direct ranges), build the
   core config. Tests mirror `experiments/tun/e5/test_tun_config.py`.
2. **Blocking** (`wfp.rs`): the test 4 rules in Rust: provider and sublayer GUIDs, block-all, allow the core by
   path, the tunnel adapter by LUID, home ranges, DHCP, DNS block; one atomic change that replaces old rules.
   Removal deletes only Droxy's provider. Rules are not boot-persistent.
3. **Service** (`service.rs`, `runner.rs`): LocalSystem service. Start = TUN on: check the install folder and
   core hash, write the config into the protected folder, start the core in a job object with a clean
   environment, wait for the adapter, add the rules, watch the core (restart with backoff; rules stay), write
   `snapshot.json` once a second. Stop = remove rules, stop the core. Service permissions: the owner may start,
   query and send controls, **not stop**. Unknown control numbers do nothing.
4. **Install, apply, uninstall, unblock** (`admin.rs`): run by the owner elevated. Install copies the files into
   `C:\Program Files\Droxy\`, compares hashes, sets permissions, creates the service. `apply` shows the full
   difference and needs a typed confirmation. `unblock` is the way back.
5. **Droxy** (`src/proxy_gui/tunservice.py`): read the snapshot, start the service (list arguments, no shell),
   ask for the administrator prompt to turn off, show truthful state (unknown when the snapshot is old).
6. **Later slices:** controller pipe restricted to the system account (test 2 is unproven), live route switching,
   live connections and speeds, DNS and IPv6 leak tests, the Pi SSH link with its own key, Shadowsocks / VMess.

## Global constraints

- Claude runs nothing as administrator and runs no install or removal; the owner does, after comparing the
  SHA-256 values Claude lists.
- No endpoint a user program can connect to. No listening port from the service or the core.
- Secrets never appear in the snapshot, logs or screens.
- Never call it 100% secure. If the owner's daily account is an administrator, a prompt is a weak wall.
- A permission-check refusal means stop and tell the owner.

## Review focus

1. A crash or kill of the core or service leaves traffic blocked, and `unblock` or a restart gets the owner back.
2. The settings file is wrong, huge or has a link in place of a file: refused, nothing changes.
3. The core cannot start (bad route, port in use): the service says why and backs off; rules stay.
4. A new adapter gets a new ID after a core restart: rules are replaced in one step with no open gap.
5. The service is started twice, or stopped while starting.
