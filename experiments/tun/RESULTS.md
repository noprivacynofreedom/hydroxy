# TUN first tests: results

Plan: `docs/superpowers/plans/2026-12-02-tun-first-tests.md`. Core: Mihomo Meta v1.19.33, built `with_gvisor`.

| Test | Result |
|---|---|
| 1. Elevated .NET question | **NOT RUN** (step 1 only: the Windows C# compiler is present) |
| 2. Control pipe permissions | **INCOMPLETE**: the restriction is not proven yet |
| 3. SSH from the core | **PASS** against the Pi (see below) |
| 4. Blocking and recovery | **NOT RUN** |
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
