# TUN first tests: results

**Latest, 2 December 2026 (owner's runs):** test 1 **FAIL** (`e1/result.txt`, 08:11): the elevated .NET probe
tried to load code named in a user setting (1 attempt; the ordinary-rights control also showed 1). The settings
were removed afterwards. So, as the design says, the service and approval tool must be **native code**, and a
compiler has to be chosen. The restart check of test 4 was **skipped by the owner** ("im not restarting"): that a
restart clears the rules is Windows' documented behaviour for such rules, but it is not tested here. Rows below
that say otherwise are older.

Plan: `docs/superpowers/plans/2026-12-02-tun-first-tests.md`. Core: Mihomo Meta v1.19.33, built `with_gvisor`.

| Test | Result |
|---|---|
| 1. Elevated .NET question | **NOT RUN** (step 1 only: the Windows C# compiler is present) |
| 2. Control pipe permissions | **INCOMPLETE**: the restriction is not proven yet |
| 3. SSH from the core | **PASS** against the Pi (see below) |
| 4. Blocking and recovery | **INCOMPLETE**: steps 1-5 passed; restart check not run (see below) |
| 5. TUN, DNS, leaks | **NOT RUN** |

## Test 2, 2 December 2026

**Source read** (tag v1.19.33): `hub/route/server.go` `startPipe` serves the pipe with an **empty secret**.
`adapter/inbound/listen_windows.go` `ListenNamedPipe` takes permissions only from the environment setting
`LISTEN_NAMEDPIPE_SDDL`; if empty it uses `D:PAI(A;OICI;GWGR;;;BU)(A;OICI;GWGR;;;SY)` (all local users).

**Run:** `python -B experiments\tun\e2\pipe_probe.py` (temporary cores as the normal user; own pipes only).

| Case | Normal user | Could open to change permissions | Listening TCP/UDP ports |
|---|---|---|---|
| A default | opened; `200 OK` **without a password** | yes | none |
| B this user + system | opened; `200 OK` without a password | yes | none |
| C system only | "not found": the core logged `serve error ... Access is denied` | not testable | none |
| D invalid setting | "not found": `listen error: The parameter is incorrect` | not testable | none |

The core kept running in every case.

**What this shows**
- Default permissions give a normal user the controller with no password. Seen, not just read.
- Case C is **not** the expected "access denied": a core running as the normal user cannot serve a
  system-only pipe, so there was nothing to open. Whether a core running as the system account serves it and
  refuses the owner is **unproven**. That needs the system-account run (test 5, step 4), which needs the owner.
- An invalid setting gives no pipe. A **missing or empty** setting gives the open default, so the service must
  set it, then check the live pipe's permissions, and refuse to run otherwise.
- In A and B the creating user could open the pipe to change its permissions. Under the system account the
  creator is different; test that too.

## Test 3, preparation

Source read (tag v1.19.33, `adapter/outbound/ssh.go`, `constant/path.go`):
- **An empty `host-key` accepts any server.** A non-empty list rejects a mismatch.
- `private-key` is either the key text or a path; a path outside the core's folder needs `SAFE_PATHS`.
- No UDP. One SSH connection is shared; after it drops, the next request connects again.

Self-test, no Pi and no network: the core accepted both test configs; the script refuses an empty host key; its
relay passes data and cuts the link. The reconnect check uses that relay on this PC, so the Pi is not restarted.
It tests a dropped connection, not a restarted Pi.

## Test 3, 2 December 2026: PASS

Real run with the temporary key, usual tunnel running. Final full run (times are medians of ten):

| Check | PI-DIRECT | PI-WARP |
|---|---|---|
| WARP state | off (expected) | on (expected) |
| New connection: core's SSH / usual tunnel | 94 / 140 ms | 114 / 215 ms |
| Kept request: core's SSH / usual tunnel | 39 / 62 ms | 43 / 62 ms |
| 20 parallel requests | 20/20 | 20/20 |
| Back after its link was cut | 0.3 s | 0.5 s |

Wrong host key: 0/3 requests succeeded. The usual tunnel worked on both routes afterwards.
Not tested: a restarted Pi, long runs, heavy load.

**Failed runs before that, and why**
- `worked before drop: False`, back after about 10 s: the script tried the wrong key **before** the reconnect
  check. After those failures the Pi closed new SSH connections from this PC for a while, with the right key
  too. Compared directly: relay and direct connections worked first time before any wrong-key attempt; a direct
  connection with the right key failed 3 times straight after. The Pi runs OpenSSH 10.0, which has
  `PerSourcePenalties` on by default: the **likely** cause (the Pi's logs were not read).
- "the test core did not start listening": the core's port opens TCP **and** UDP; the script only checked TCP,
  and the core logged that Windows refused the UDP bind. The script now picks random ports free for both.

**What Droxy must do because of this:** after a rejected SSH handshake or sign-in, do not retry in a tight loop.
Stop, back off, and show why. Otherwise this PC can be shut out of new SSH connections to the Pi, including the
usual tunnel's reconnect (an inference from the behaviour above).

## Found on the way, and fixed

Droxy's Clash-profile start (used only without `data/routing.json`; a saved setup exists on this PC) removed
`external-controller` but kept `external-controller-pipe`, `-unix`, `-tls`, and other listener keys
(`listeners`, `tunnels`, `ss-config`, `vmess-config`, `tuic-server`). All are now removed, including quoted keys
and lists starting at the left edge. Test added in `tests/test_core.py`; 214 tests pass; `dist/Droxy.pyzw`
rebuilt, **not yet applied**. Still true: this path edits YAML line by line (an unusual layout could slip
through), and a `dns: listen:` entry inside a profile is not removed.

## Clash Verge's pipes, from public source (main branches, read 2 December 2026)

Not matched to the installed version, and nothing on this PC was inspected. No release note read says when this
began.

- **Core pipe, service mode** (`clash-verge-service-ipc`, `src/core/manager.rs`): the core is started with
  `-ext-ctl-pipe` and `LISTEN_NAMEDPIPE_SDDL` = `D:P(A;;GA;;;<owner>)(A;;GA;;;SY)(A;;GA;;;BA)`; the same
  permissions are applied again to the live pipe.
- **Core pipe, sidecar mode** (`clash-verge-rev`, `core/manager/state.rs`, `core/owner_identity.rs`): same
  string, set by the environment setting only.
- So the open default is **not** used. The owner's account, the system and administrators have full access.
  With mihomo's pipe taking no password, **any program running as the owner could control that core** (an
  inference from these two facts, not tested against Clash Verge).
- **The service's own pipe** (`src/core/server.rs`) is a different one:
  `D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;0x0012019b;;;AU)`, which lets signed-in accounts (Authenticated Users) read
  and write. What the service then checks (`auth.rs` and related) was **not read**, so this does not show a flaw.

Droxy's core uses a password-protected loopback controller and no pipe.

## Test 4, 2 December 2026, 07:56: steps 1-5 PASS, incomplete

Run by the owner with `run-tests.ps1`; output in `results/result-test4.txt`. All checks said ok.

- The removal tool said `removed 0 filters` twice on the clean PC.
- While blocked: an ordinary program and one tied to the real network adapter could not connect; the allowed
  program, the router and the Pi could be reached.
- The internet came back after: the block ending by itself, a killed self-removing block, the removal tool
  (13 rules removed) and the safety timer alone. The final cleanup found 0 rules.
- A connection opened before the block stopped working during it (one outbound TCP connection). Whether it works
  again afterwards was not checked.

**Not tested:** restart of Windows (step 6 of the plan), sleep and wake, a network adapter change, and
**IPv6 blocking** (this PC had no working IPv6 before the block). UDP was not probed.

Test 1: `run-tests.ps1` should have started it afterwards. No `e1/result.txt` exists, so it has no result.

## TUN trial (a first, timed tunnel; part of test 5)

Built 2 December 2026: `tunnel-trial.ps1`, `e5/`. Checked: 8 settings tests pass; the core accepts `e5/trial.json`;
the updated blocking programs compile and the layout self-check passes. **Not checked:** the two PowerShell scripts
(the app permission check blocked a syntax check earlier), and the tunnel has **not run**.
It uses the existing SSH tunnel (127.0.0.1:1082), not the core SSH link from test 3, so no key is added to the Pi.
Not covered: a packet capture, the system-account pipe check, IPv6, UDP DNS captured on the wire.

### Trial result, 2 December 2026, 08:48: PASS (run by the owner)

Core v1.19.33 with `e5/trial.json`, the blocking rules (17), through the existing SSH tunnel on 127.0.0.1:1082.
All checks said ok: tunnel adapter up; an ordinary program reached the internet; `warp=on`; a fresh name was
answered with a tunnel address (198.18.x); a program tied to the real network card was blocked; a UDP packet got
no answer; the Pi answered; the core listened on no TCP port and held no UDP socket. With the core killed on
purpose, an ordinary program and a bound program stayed blocked. Afterwards the adapter was gone and the internet
worked.

**Skipped by the script:** the router lookup checks (this PC's router did not answer the test lookup before the
trial), so "lookups to the router do not leak" is **not shown**. Not tested: IPv6, packet capture, long runs,
sleep, another VPN. Programs using Droxy's own local proxy would still reach the Pi after the tunnel dies.
