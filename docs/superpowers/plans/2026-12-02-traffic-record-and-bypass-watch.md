# Traffic Record and Bypass Watch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Droxy records how much goes where through its core, flags connections going around it, and says who can learn what, with evidence labels.

**Architecture:** A collector thread, alive whenever the core runs (tray included), samples the core and the Windows TCP table. Accounting, sorting and metadata rules are pure modules; saving is a separate encrypted store; a new Traffic tab reads copies.

**Tech Stack:** Python 3.12 standard library, tkinter, ctypes, `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-02-traffic-record-design.md` (approved 2 December 2026). Read it first, then `repo_map.md`.

## Global Constraints

- Standard library only. No admin rights, no service, no TUN. Core and controller on 127.0.0.1.
- Nothing leaves the PC for these features. No name, address or location lookups.
- External commands are fixed argument lists, `shell=False`.
- Only the main thread touches widgets.
- Recorded per connection: program, destination name, destination address, port, TCP/UDP, rule, route chain, times, bytes. Never paths, queries, headers or contents.
- Saving is off until switched on. Keep 7 days by default; choices 1, 7, 30. Write at most once a minute and on exit.
- `core.log`: two files of at most 2 MB each.
- Core sample every 1 s; Windows TCP table every 2 s.
- At most 5,000 groups a day; the smallest merge into `other` with bytes kept.
- Tray cost: under 0.5% of one CPU core and record memory under 50 MB with 200 open connections.
- Wording: "outside Droxy" (never "unprotected"), "through Droxy" (never "everything sent"), "totals do not match" (never clamp to zero). Evidence labels: **Measured**, **Expected**, **Unknown**.
- Tests make no visible window (follow `tests/test_startup.WindowBase`) and never read or write the real `data/`.
- All commands run from `REDACTED\src`. Full suite: `python -B -m unittest discover -s tests` (213 pass before Task 1).
- **Checkpoint** (last step of each task): full suite passes; then commit if the folder is a Git repository, else copy `src/` to `_old/checkpoints/task-N/`.

## Review Focus

1. PC sleeps, or the core restarts between two samples: a gap is recorded; no spike, no negative amount. (Tasks 3, 7)
2. Droxy restarts on the same day with saving on: the day's saved data is added to, never overwritten. (Task 4)
3. A day file is damaged or cannot be decrypted: Droxy starts, says so, and neither deletes nor overwrites it. (Task 4)
4. A destination name is very long or holds control characters: it is cleaned and cut to 253 characters. (Task 3)
5. The Windows table cannot be read: the screen says it cannot check, never that nothing is going around. (Tasks 5, 7, 9)

## File structure

| File (`src/proxy_gui/`) | Responsibility |
|---|---|
| `record.py` (new) | Pure accounting |
| `recordstore.py` (new) | Settings, encrypted day files, expiry, delete |
| `wintable.py` (new) | ctypes: TCP table, program names, adapters |
| `bypass.py` (new) | Pure sorting of connections, TUN detection |
| `metadata.py` (new) | Pure "who can learn what" with evidence labels |
| `collector.py` (new) | The thread joining the above |
| `trafficview.py` (new) | Traffic tab |
| `core.py`, `routing.py`, `app.py` (change) | Log cap, process names, setup copy, wiring |
| `tools/probe_core.py` (new) | Throwaway real-core measurements |

---

### Task 1: Measure the bundled core

The design depends on how this core counts. Measure before writing accounting code.

**Files:** Create `tools/probe_core.py`. Create `docs/core-behaviour.md`.

- [ ] **Step 1: Write the probe.** It uses only temporary folders and free 127.0.0.1 ports, needs no internet, and stops both cores in a `finally` block. A local HTTP server sends 100 MB at a limited rate (about 10 s). Core B is a plain upstream with a mixed port. Core A has `find-process-mode: always`, an authenticated loopback controller, two `socks5` proxies pointing at B, a second one with `dialer-proxy` set to the first, and rules `MATCH,ROUTE` only. Download once with `ROUTE` on `DIRECT` and once on the chain, sampling `/connections` every second.
- [ ] **Step 2: Run it.** `python -B ..\tools\probe_core.py`
  Expected: for each run, printed values for: core download total; sum of each connection id's last-seen download; number of connection entries seen; each entry's `chains`; whether `metadata.process` is filled.
- [ ] **Step 3: Record the answers** in `docs/core-behaviour.md`: do chains create extra entries; if so, which field identifies them; does the sum ever exceed the total; what `chains` lists for a chain; are program names filled. **If entries cannot be told apart reliably, stop and report to the owner.**
- [ ] **Step 4: Checkpoint.**

### Task 2: Log cap, program names, setup copy

**Files:** Modify `core.py` (`_note`, `_reader`, `_start`, `_build_config`, `REPLACED_KEYS`), `routing.py` (`build_core_config`). Test: `tests/test_core.py`, `tests/test_routing.py`.

**Interfaces — Produces:**
- `core.LOG_LIMIT = 2 * 1024 * 1024`; `CappedLog(path: Path, limit: int = LOG_LIMIT)` with `.write(line: str) -> None`, `.delete() -> None`. Rolls to `<name>.1`, keeping one old file. Opens once and keeps the handle until it rolls.
- `CoreManager.delete_log() -> None` (also clears `lines`; works while the core runs).
- `routing.public_setup(data: dict) -> dict`: server names and types, chains, active; no host, key or password.
- `CoreManager.run_setup: dict | None` = `public_setup(applied)` for a setup start, `None` for a Clash-profile start. `CoreManager.run_id: int`, plus one on each successful launch.

- [ ] **Step 1: Failing tests**

```python
def test_log_rolls_and_never_exceeds_two_files(self):
    log = core.CappedLog(Path(self.tmp) / "core.log", limit=100)
    for _ in range(50):
        log.write("x" * 20)
    files = sorted(p.name for p in Path(self.tmp).iterdir())
    self.assertEqual(files, ["core.log", "core.log.1"])
    self.assertTrue(all((Path(self.tmp) / f).stat().st_size <= 100 for f in files))

def test_generated_config_names_programs(self):
    config = json.loads(routing.build_core_config(setup_with(), 7897, None))
    self.assertEqual(config["find-process-mode"], "always")

def test_public_setup_holds_no_address_or_key(self):
    text = json.dumps(routing.public_setup(setup_with()))
    self.assertNotIn("127.0.0.1", text)
    self.assertNotIn("private-key", text)
```

Also: `delete()` removes both files; a profile start emits exactly one `find-process-mode: always` even when the profile already sets another value.

- [ ] **Step 2: Run, expect FAIL.** `python -B -m unittest tests.test_core tests.test_routing`
- [ ] **Step 3: Implement.** Add `find-process-mode` to `REPLACED_KEYS` and to the appended overrides.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Checkpoint.**

### Task 3: Accounting

**Files:** Create `record.py`. Test: `tests/test_record.py`.

**Interfaces — Consumes:** `docs/core-behaviour.md` (which entries to leave out). **Produces:**
- `clean(text: str, limit: int = 253) -> str`
- `@dataclass(frozen=True) class Key: program, host, address: str; port: int; network, rule, route, setup: str; evidence: tuple[str, ...]`
- `@dataclass class Hour: rows: dict[Key, list]  # [down, up, first, last]; core_down: int; core_up: int; gaps: list[tuple[float, float, str]]; sightings: dict[tuple[str, str, int, str], list]  # (program, address, port, kind) -> [first, last]`
  with `unattributed() -> tuple[int, int]` and `mismatch() -> bool`.
- `class Ledger: hours: dict[int, Hour]  # key = epoch seconds at the hour's start`
  - `add_sample(connections: dict, run_id: int, wall: float, setup: str = "", evidence: Callable[[dict], tuple] = lambda item: ()) -> None`
  - `add_gap(start: float, end: float, reason: str) -> None` (split at hour edges)
  - `add_sighting(program: str, address: str, port: int, kind: str, wall: float) -> None`
  - `copy_since(wall: float) -> dict[int, Hour]`
- `merge(a: Hour, b: Hour) -> Hour`; `cap_day(hours: dict[int, Hour], limit: int = 5000) -> None`
- `summarise(hours: dict[int, Hour], by: str) -> list[tuple[str, int, int, list[Key]]]` (`by` is `"program"` or `"destination"`, largest first)

Rules: add the increase per connection id. A new `run_id`, or core totals going backwards, resets the baseline to zero (a new run's first sample counts in full). `route` is the core's `chains` reversed, joined with ` > `.

- [ ] **Step 1: Failing tests** (helper `sample(total_down, total_up, *items)` and `item(id, down, up, **metadata)`)

```python
def test_counts_only_the_increase_and_keeps_closed_connections(self):
    ledger = record.Ledger()
    ledger.add_sample(sample(100, 10, item("a", 100, 10)), run_id=1, wall=3600.0)
    ledger.add_sample(sample(250, 10, item("a", 250, 10)), run_id=1, wall=3601.0)
    ledger.add_sample(sample(250, 10), run_id=1, wall=3602.0)
    hour = ledger.hours[3600]
    self.assertEqual([v[:2] for v in hour.rows.values()], [[250, 10]])
    self.assertEqual(hour.unattributed(), (0, 0))

def test_bytes_the_list_never_showed_are_unattributed(self):
    ledger = record.Ledger()
    ledger.add_sample(sample(900, 0, item("a", 400, 0)), 1, 3600.0)
    self.assertEqual(ledger.hours[3600].unattributed(), (500, 0))

def test_more_recorded_than_total_is_a_mismatch_not_zero(self):
    ledger = record.Ledger()
    ledger.add_sample(sample(100, 0, item("a", 300, 0)), 1, 3600.0)
    self.assertEqual(ledger.hours[3600].unattributed(), (-200, 0))
    self.assertTrue(ledger.hours[3600].mismatch())

def test_core_restart_makes_no_negative_or_spike(self):
    ledger = record.Ledger()
    ledger.add_sample(sample(5000, 0, item("a", 5000, 0)), 1, 3600.0)
    ledger.add_sample(sample(70, 0, item("b", 70, 0)), 2, 3610.0)
    self.assertEqual(ledger.hours[3600].core_down, 5070)

def test_hostile_destination_names_are_cleaned(self):
    self.assertEqual(record.clean("a\r\nb\x00" + "c" * 400), ("ab" + "c" * 400)[:253])
```

Also: name absent → `host == ""` and address kept; `sniffHost` used when `host` is empty; two connections with equal fields share a row; a gap across an hour edge is split; `merge` adds bytes, takes earliest/latest times, joins gaps and sightings; `cap_day` leaves 5,000 groups with identical byte totals and an `other` row; the entries Task 1 says to leave out are not counted.

- [ ] **Step 2: Run, expect FAIL.** `python -B -m unittest tests.test_record`
- [ ] **Step 3: Implement `record.py`.**
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Checkpoint.**

### Task 4: Encrypted store

**Files:** Create `recordstore.py`. Test: `tests/test_recordstore.py`.

**Interfaces — Consumes:** `record.Hour`, `Key`, `merge`, `cap_day`; `wireguard.protect(str) -> str`, `unprotect(str) -> str`. **Produces:**
- `@dataclass class Settings: save: bool = False; keep_days: int = 7; expected: tuple[str, ...] = ()`
- `class Store(folder: Path, protect=wireguard.protect, unprotect=wireguard.unprotect, session: str | None = None)` (`session` defaults to a new random token)
  - `settings() -> Settings`; `put_settings(s: Settings) -> None` (rejects `keep_days` outside 1, 7, 30)
  - `save(hours: dict[int, Hour], setups: dict[str, dict]) -> None`: each day file holds hour → session → `Hour`. A save replaces only **this session's** entries for the given hours. Writes a temporary file, then `os.replace`.
  - `load(since: float, now: float, skip_session: str | None = None) -> dict[int, Hour]` (merges sessions); `setups: dict[str, dict]` (filled by `load`); `damaged: list[str]`
  - `last_saved() -> float | None`; `expire(now: float) -> int`; `delete_all() -> None`
- Files: `data/record/YYYY-MM-DD.bin` (local date), content = `protect(json)`. A setup id is the first 12 hex of SHA-256 of the public setup's JSON; setups are saved inside the encrypted day file.

- [ ] **Step 1: Failing tests** (inject reversible fake `protect`; one extra Windows-only test round-trips real DPAPI)

```python
def test_a_restart_in_the_same_hour_adds_and_never_overwrites(self):
    self.store.save({HOUR_9: hour(100)}, {})
    second = recordstore.Store(self.folder, fake_protect, fake_unprotect)
    second.save({HOUR_9: hour(200)}, {})
    second.save({HOUR_9: hour(250)}, {})   # the same run saving again replaces its own part
    self.assertEqual(second.load(0, HOUR_9 + 60)[HOUR_9].core_down, 350)

def test_a_damaged_day_is_reported_and_left_untouched(self):
    path = self.folder / "2026-12-02.bin"
    path.write_text("rubbish", encoding="utf-8")
    self.assertEqual(self.store.load(0, HOUR_10), {})
    self.assertEqual(self.store.damaged, ["2026-12-02.bin"])
    self.store.save({HOUR_9: hour(1)}, {})
    self.assertEqual(path.read_text(encoding="utf-8"), "rubbish")

def test_saved_text_holds_no_destination_in_clear(self):
    real = recordstore.Store(self.folder)
    real.save({HOUR_9: hour(5, host="private.example")}, {})
    self.assertNotIn(b"private.example", next(self.folder.glob("*.bin")).read_bytes())

def test_saving_is_off_by_default(self):
    self.assertEqual((self.store.settings().save, self.store.settings().keep_days), (False, 7))
```

A damaged day's new data goes to `YYYY-MM-DD.new.bin`, which `load` also reads. Also: `expire` removes only days older than `keep_days`; `delete_all` removes day files, `.new.bin` and temporaries; `keep_days=5` raises `ValueError`; settings survive reload.

- [ ] **Step 2: Run, expect FAIL.** `python -B -m unittest tests.test_recordstore`
- [ ] **Step 3: Implement.** Call `cap_day` before encrypting.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Checkpoint.**

### Task 5: Windows facts through ctypes

**Files:** Create `wintable.py`. Test: `tests/test_wintable.py`.

**Interfaces — Produces:**
- `class TableError(OSError)`
- `@dataclass(frozen=True) class Tcp: local_ip: str; local_port: int; remote_ip: str; remote_port: int; state: int; pid: int` (`LISTEN = 2`, `ESTABLISHED = 5`; IPv4-mapped addresses returned as IPv4)
- `tcp_table() -> list[Tcp]` (`GetExtendedTcpTable`, `TCP_TABLE_OWNER_PID_ALL`, both families; retries up to 3 times on insufficient buffer; raises `TableError`)
- `program_name(pid: int) -> str` (`QueryFullProcessImageNameW` with limited-information access; `""` if refused; cache per pid is cleared when the pid leaves the table)
- `@dataclass(frozen=True) class Adapter: index: int; name: str; description: str; kind: int; subnets: tuple[str, ...]; physical: bool`
- `adapters() -> list[Adapter]` (`GetAdaptersAddresses`); `public_interface() -> int | None` (`GetBestInterfaceEx` for `1.1.1.1`; asks the routing table only, sends nothing)

`physical` is true only for Ethernet (6) or Wi-Fi (71) types whose name and description hold none of: `mullvad`, `wireguard`, `wintun`, `tap-`, `tunnel`, `meta`, `mihomo`, `virtual`, `hyper-v`, `vethernet`.

- [ ] **Step 1: Failing tests** (real Windows calls, loopback only; skipped elsewhere)

```python
def test_a_real_loopback_connection_is_listed_with_our_pid(self):
    server = socket.create_server(("127.0.0.1", 0))
    client = socket.create_connection(server.getsockname())
    try:
        rows = wintable.tcp_table()
        mine = [r for r in rows if r.local_port == client.getsockname()[1] and r.state == wintable.ESTABLISHED]
        self.assertEqual((mine[0].pid, mine[0].remote_port), (os.getpid(), server.getsockname()[1]))
    finally:
        client.close(); server.close()
```

Also: the same over `::1`; the server socket appears with `LISTEN`; `program_name(os.getpid())` ends in `.exe`; every adapter subnet parses with `ipaddress.ip_network`; the pure row decoder turns `::ffff:192.168.1.5` into `192.168.1.5`; a stubbed failing API call raises `TableError`.

- [ ] **Step 2: Run, expect FAIL.** `python -B -m unittest tests.test_wintable`
- [ ] **Step 3: Implement.** Declare `argtypes` and `restype` for every call.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Checkpoint.**

### Task 6: Sorting connections

**Files:** Create `bypass.py`. Test: `tests/test_bypass.py`.

**Interfaces — Consumes:** `wintable.Tcp`, `Adapter`. **Produces:**
- Kinds: `OUTSIDE = "outside Droxy"`, `TUNNEL_PORT = "outside Droxy: straight into the tunnel"`, `TUNNEL = "tunnel link"`, `INCOMING = "incoming"`, `HOME = "home network"`
- `@dataclass(frozen=True) class Context: core_pid: int | None; core_port: int; tunnel_ports: tuple[int, int]; pi_host: str; home_subnets: tuple[str, ...]; ssh_pid: int | None`
- `context_from(table, adapters, names: Callable[[int], str], core_pid, cfg) -> Context` (`ssh_pid` only when one `ssh.exe` pid listens on both tunnel ports)
- `classify(table: list[Tcp], ctx: Context) -> list[tuple[Tcp, str]]` (established rows only; unlisted cases are omitted)
- `proxy_tun(table, adapters: list[Adapter], public_index: int | None) -> bool`: true if the adapter at `public_index` has name or description containing `meta` or `mihomo` as a whole word, or any remote address is in `198.18.0.0/15`.

Apply the spec's table, first match wins. "Home" = inside `home_subnets` (physical adapters only), link-local or multicast.

- [ ] **Step 1: Failing tests.** One test per row of the spec's sorting table, plus:

```python
def test_private_address_not_on_our_subnet_is_outside(self):
    self.assertEqual(kinds(row(remote="10.9.9.9")), [bypass.OUTSIDE])

def test_ssh_to_a_remote_pi_is_the_tunnel_link(self):
    ctx = dataclasses.replace(CTX, pi_host="203.0.113.7")
    self.assertEqual(kinds(row(remote="203.0.113.7", rport=22, pid=CTX.ssh_pid), ctx=ctx), [bypass.TUNNEL])

def test_a_vpn_adapter_is_not_a_proxy_tun(self):
    vpn = adapter(7, "Mullvad", "WireGuard Tunnel")
    self.assertFalse(bypass.proxy_tun([], [vpn], 7))

def test_the_core_adapter_and_fake_addresses_are(self):
    self.assertTrue(bypass.proxy_tun([], [adapter(9, "Meta", "Meta Tunnel")], 9))
    self.assertTrue(bypass.proxy_tun([row(remote="198.18.0.4")], [], None))
```

Also: IPv6 global address on a home /64 is `HOME`; a VPN subnet is not in `home_subnets`.

- [ ] **Step 2: Run, expect FAIL.** `python -B -m unittest tests.test_bypass`
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Checkpoint.** The adapter name check against a real Clash Verge TUN is done in Task 10.

### Task 7: Collector

**Files:** Create `collector.py`. Modify `app.py` (`__init__`, `_live_tick`, `exit_app`, `_session_end`). Test: `tests/test_collector.py`.

**Interfaces — Consumes:** Tasks 2–6; `CoreManager.controller`, `running`, `pid`, `run_id`, `run_setup`. **Produces:**
- `class Collector(core, cfg, store: Store, table=wintable.tcp_table, adapters=wintable.adapters, public_interface=wintable.public_interface, names=wintable.program_name, vpn_status=..., clock=time.time)`
  - `start()`, `stop()` (stop does a final save if saving is on)
  - `step() -> None`: one tick; the thread calls it every second; tests call it directly
  - `note_web_test(route: str, warp: str, exit_seen: bool) -> None` (main thread; keeps yes/no and time only)
  - `snapshot(since: float) -> View` where `View(hours, watch: str, live_bypass: list[tuple[str, str, int, str]])` and `watch` is `"ok"`, `"cannot check"` or `"stopped: proxy TUN"`
- Evidence tags written into `Key.evidence`: `"ssh-tunnel"` (tunnel ports owned by `ssh.exe`, checked ≤60 s), `"vpn-on"` / `"vpn-off"` (≤60 s), `"warp-on"` and `"exit-seen"` (web test on the same route ≤600 s), `"warp-before"` (a `warp=on` test on that route since this core run began).
- VPN status is asked with the fixed command in `vpn.py`, at most every 60 s.

Rules: every shared read or write is under one lock; `snapshot` returns copies. The core stopped → gap `"core stopped"`. At start, if `store.last_saved()` exists, add a gap from then to now, `"Droxy was not running"`. `cap_day` runs on the in-memory ledger once a minute. The Traffic tab's saved ranges are `store.load(..., skip_session=store.session)` merged with `snapshot`, so nothing counts twice. More than 5 s between steps → gap `"not running (sleep or pause)"` and no catch-up rate. Core call fails → gap `"core did not answer"`. Table every 2nd step. Save at most every 60 s. `expire` at start and once a day. A step never raises out of the thread.

- [ ] **Step 1: Failing tests** with fake core, table and clock:

```python
def test_a_long_pause_is_a_gap_not_a_spike(self):
    self.c.step(); self.clock.now += 3600; self.c.step()
    reasons = [g[2] for h in self.c.snapshot(0).hours.values() for g in h.gaps]
    self.assertIn("not running (sleep or pause)", reasons)

def test_unreadable_table_says_cannot_check(self):
    self.table.fail = True
    self.c.step(); self.c.step()
    view = self.c.snapshot(0)
    self.assertEqual((view.watch, view.live_bypass), ("cannot check", []))

def test_old_web_test_is_not_evidence(self):
    self.c.note_web_test("PI-WARP", "on", True)
    self.clock.now += 601
    self.c.step()
    keys = [k for h in self.c.snapshot(0).hours.values() for k in h.rows]
    self.assertTrue(keys)
    self.assertFalse(any("warp-on" in k.evidence for k in keys))
```

Also: proxy TUN → `watch == "stopped: proxy TUN"`, one open gap, no sightings; nothing is written while `save` is false; switching `save` on writes within 60 s; `stop()` writes; an exception from any source leaves the next step working; in `tests/test_smooth.py`-style window test, the collector keeps stepping after `enter_lite()`.

- [ ] **Step 2: Run, expect FAIL.** `python -B -m unittest tests.test_collector`
- [ ] **Step 3: Implement and wire.** `App` starts it after construction; `home.apply_snapshot` stays as it is for the graphs. Tests construct `App` with the collector thread not started (`App.run_startup` starts it, which tests do not call).
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Checkpoint.**

### Task 8: Who can learn what

**Files:** Create `metadata.py`. Test: `tests/test_metadata.py`.

**Interfaces — Consumes:** `record.Key`, public setup dict. **Produces:**
- `MEASURED, EXPECTED, UNKNOWN = "Measured", "Expected", "Unknown"`
- `@dataclass(frozen=True) class Note: observer: str; learns: str; label: str`
- `explain(key: Key, setup: dict | None) -> list[Note]`; `explain_bypass(kind: str, port: int, vpn: str) -> list[Note]`; `port_note(port: int) -> str` (says it is a guess from the port)

Observers, each only when on the path: This PC's DNS resolver, Home router, Internet provider, VPN provider, The Pi, Cloudflare (WARP), Proxy server, Website.

Required behaviour: a route name proves nothing. `"ssh-tunnel"` makes the Pi leg Measured. Without `"warp-on"` or `"warp-before"`, everything after the Pi is Unknown; with `"warp-before"` it is Expected. `"warp-on"` / `"exit-seen"` may make only the row they tested Measured, worded as how the route behaved in a test. No VPN tag → VPN rows Unknown. Which resolver a program used is always Unknown. `setup is None` → earlier hops Unknown. No text says what an observer stores, or "safe", "secure", "anonymous" or "unprotected".

- [ ] **Step 1: Failing tests**

```python
def test_a_route_name_proves_nothing(self):
    notes = metadata.explain(key(route="PI-WARP", evidence=()), None)
    self.assertNotIn(metadata.MEASURED, [n.label for n in notes])

def test_after_the_pi_is_unknown_without_a_warp_test(self):
    notes = metadata.explain(key(route="mine", evidence=("ssh-tunnel",)), SETUP)
    self.assertEqual({n.label for n in notes if n.observer == "Internet provider"}, {metadata.UNKNOWN})

def test_no_forbidden_words(self):
    for k in every_route_and_evidence_combination():
        text = " ".join(n.learns for n in metadata.explain(k, SETUP)).lower()
        self.assertFalse(any(w in text for w in ("safe", "secure", "anonymous", "unprotected", "stores", "logs ")))
```

Also: direct route (provider sees address, timing, size); WireGuard first hop; VPN on with direct; each of the three labels appears in at least one asserted case.

- [ ] **Step 2: Run, expect FAIL.** `python -B -m unittest tests.test_metadata`
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Checkpoint.**

### Task 9: Traffic tab

**Files:** Create `trafficview.py`. Modify `app.py` (`MAIN_TABS` gains `("traffic", "Traffic")` after Connections; `_view_traffic`; `_view_state` returns `(tab,)` for it; logs "Delete log" button on the Logs tab), `home.py` (where an IP or WARP test result arrives, call `collector.note_web_test`). Test: `tests/test_trafficview.py`.

**Interfaces — Consumes:** `Collector.snapshot`, `Store`, `record.summarise`, `metadata.explain`, `explain_bypass`. **Produces:** `class TrafficView(app)` with `refresh() -> None`, built once and updated in place like `ConnectionsView`.

Contents, top to bottom: range (**This run**, **Today**, **7 days**; the last two need saving on); "Through Droxy" totals; **Unattributed** or **totals do not match**; gaps with reasons; group by program or destination; table (Treeview, existing style, rows updated by id); selected row's "Who can learn what / Why Droxy says this"; **Outside Droxy** list with amount "unknown"; separate collapsed lists for expected programs, home network and incoming; watch state; fixed limits note ("Short connections can be missed. Most UDP, such as voice and games, does not appear. Unfamiliar TUN tools may not be detected."); **Save record** switch with the DPAPI sentence "Encrypted for your Windows account. This does not protect it from programs running as you."; keep 1 / 7 / 30; **Delete record** (confirms); **Mark as expected**. Switching saving on asks for confirmation. Loading saved days goes through `App._run`. Damaged files are named on screen.

- [ ] **Step 1: Failing window tests** (extend `test_startup.WindowBase`, fake collector view): rows show amounts from the view; refresh keeps the same row ids and the selection; `watch == "cannot check"` shows that text and never "Nothing is going around Droxy"; mismatch shows `totals do not match`; Delete record does nothing when the confirmation is refused; switching save on and refusing leaves it off; range choices that need saving are disabled while it is off; nothing is built in lite mode.
- [ ] **Step 2: Run, expect FAIL.** `python -B -m unittest tests.test_trafficview`
- [ ] **Step 3: Implement.** Colours and widgets from `ui.py`. Refresh at most once a second.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Checkpoint.**

### Task 10: Prove it, then document

**Files:** Extend `tools/probe_core.py`. Create `tools/measure_collector.py`. Modify `README.md`, `docs/DOCUMENTATION.md`, `repo_map.md`.

- [ ] **Step 1: Real-core accuracy.** Run Task 1's two downloads through `Collector.step`. Expected: right program and destination; at least 95% of 100 MB recorded; unattributed never negative.
- [ ] **Step 2: Real bypass.** While the throwaway core runs, a child process opens a direct TCP connection to a listener on this PC's home-network address, with `home_subnets` emptied for this run only (so no internet is needed). Expected: listed as outside Droxy with the child's program name.
- [ ] **Step 3: Cost.** `measure_collector.py` runs the collector for 120 s with 200 open loopback connections, no window. Expected: under 0.5% of one core; record under 50 MB. If it fails, fix before going on; do not relax the number.
- [ ] **Step 4: TUN detection on this PC.** Needs the owner: ask them to turn Clash Verge TUN on, then run a read-only command that prints only the public adapter's name and `proxy_tun(...)`. Expected: `True`. Claude does not change Clash Verge. If skipped, document it as unverified.
- [ ] **Step 5: Update docs** with the measured numbers, what is verified and what is not; change A and B to built. Remove "Droxy does not yet show everything" claims that no longer hold, keep the ones that still do.
- [ ] **Step 6: Full suite, then `python -B build.py`.** Do not start Droxy on the owner's desktop. Tell the owner to exit Droxy and run `tools\apply-update.ps1`.
- [ ] **Step 7: Checkpoint.**
