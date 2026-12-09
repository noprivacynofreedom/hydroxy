# TUN First Tests Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Answer the five unproven questions the TUN design depends on, before any service is written.

**Architecture:** Throwaway experiments in `experiments/tun/`. Tests that need no administrator rights come first. Every test that can cut the internet has its way back proven before it blocks anything. Each ends with a written pass or fail.

**Tech Stack:** Python 3.12 standard library; C# built with the compiler included in Windows (presence checked in Task 1); the existing mihomo core.

**Spec:** `docs/superpowers/specs/2026-12-02-tun-service-design.md` (approved 2 December 2026).

## Global Constraints

- **Claude runs nothing as administrator** and runs no install or removal script. The owner runs every elevated step, after Claude shows what it changes.
- **Nothing changes on the Pi, Windows settings, Clash Verge or the VPN** unless the owner confirms that step.
- If the app's permission check blocks a command, stop and tell the owner. No other route to the same information.
- No downloads without the owner's approval. Use the core already on this PC.
- Experiment code is throwaway: never imported by `src/`, never installed as a service.
- Never print or save private keys, passwords or the owner's public IP address.
- Elevated experiment programs are built and run only from a folder under `C:\Program Files\DroxyTest\`, created by the owner, who compares the source SHA-256 values Claude lists before building. A final step removes the folder.
- A failed test goes back to the owner with the evidence. Do not quietly change the design.
- Results go in `experiments/tun/RESULTS.md`: question, what was run, output, **PASS**, **FAIL** or **NOT RUN**.
- The project is not a Git repository: **Checkpoint** means the result is written to `RESULTS.md`.

## Review Focus

1. The block program crashes, is closed or is killed mid-test: the owner can still get back online. (Task 4)
2. The removal tool runs twice, or when nothing is installed: it succeeds and removes only Droxy's own rules. (Task 4)
3. A test is interrupted and leaves a user setting, process or adapter behind: each script cleans up in `finally` and has a standalone cleanup. (Tasks 1, 4, 5)
4. The VPN or Clash Verge TUN is still on: the test refuses to start, since its result would mean nothing. (Tasks 4, 5)
5. The Pi's host key differs from the pinned one: the connection is refused, never accepted. (Task 3)

---

### Task 1: Compiler, and whether an elevated .NET program loads user-chosen code

**Question:** Can the approval tool be written in .NET without a user setting getting code into it after approval?

**Files:** Create `experiments/tun/e1/Probe.cs` (prints whether it is elevated, then waits for Enter), `experiments/tun/e1/run.ps1`, `experiments/tun/RESULTS.md`.

- [ ] **Step 1: Compiler check (Claude, read-only).** Test for `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`. Missing → record it, tell the owner, and stop this task.
- [ ] **Step 2: Write `run.ps1`.** It points `COR_ENABLE_PROFILING=1`, a new random `COR_PROFILER` ID and a `COR_PROFILER_PATH` naming a file that **does not exist** at the user level (`HKCU\Environment`), after saving any old values; starts the built probe elevated; then reads new `.NET Runtime` entries from the Application event log that name that ID. `finally` restores the old values. `run.ps1 -Cleanup` restores them on its own. Nothing is loaded, because the file does not exist; a load **attempt** in the log is the evidence.
- [ ] **Step 3: Positive control.** The same probe started without elevation, with the same values (also set in the script's own process, so the child inherits them), must produce the log entry. Without it the test proves nothing → **NOT RUN** and rethink.
- [ ] **Step 4: Owner runs it.** It changes three user settings for a few seconds; the owner confirms first.
- [ ] **Step 5: Judge.** PASS = no load attempt by the elevated probe (and the control showed one). FAIL = attempt seen → the approval tool and service must be native code; ask the owner about a compiler.
- [ ] **Step 6: Checkpoint**, including that the user settings are back as before.

### Task 2: A core control pipe that only the system account can open (no admin needed)

**Question:** Can the core's controller be a named pipe with permissions Droxy chooses, with no TCP port?

**Files:** Create `experiments/tun/e2/pipe_probe.py`.

- [ ] **Step 1: Read the source first.** For the version printed by `verge-mihomo.exe -v`, find in the official mihomo source how `external-controller-pipe` is created and whether a security descriptor setting exists (expected: an environment setting for the pipe's SDDL). Record the file and lines. No such setting → **FAIL**, stop, return to the owner.
- [ ] **Step 2: Write the probe.** Temporary folder; core started as the normal user with `external-controller-pipe` set to a random name under `\\.\pipe\droxy-test-`, no `external-controller`, no mixed or DNS port, rules `MATCH,DIRECT`; core stopped in `finally`.
  - Run A: descriptor allowing the current user → opening the pipe and requesting `/version` succeeds (control).
  - Run B: descriptor allowing only the system account → the same open fails with access denied.
  - Both: the core owns no listening TCP or UDP port; only its own pipe is looked at.
- [ ] **Step 3: Run** `python -B experiments\tun\e2\pipe_probe.py`. Expected: `A: opened`, `B: access denied`, `listening ports: none`.
- [ ] **Step 4: Judge and checkpoint.** All three = PASS. This does not prove the system account can use it under run B; Task 5 checks that. Also record whether the creating user, as owner of the pipe, could change its permissions: if so, the descriptor must set another owner, retested in Task 5 under the system account.

### Task 3: The core's own SSH link to the Pi (no admin; one Pi change by the owner)

**Question:** Can the core reach the Pi and both routes without local ports, safely and fast enough?

**Files:** Create `experiments/tun/e3/ssh_probe.py`, `experiments/tun/e3/README.md`.

**Interfaces:** the probe takes `--key PATH --host-key "ssh-ed25519 AAAA..."` and never prints either file's contents.

- [ ] **Step 1: Write the owner's steps** in the README: make a new key with `ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\droxy_test" -N '""'`; add its **public** line to the Pi account's `authorized_keys` with the options `restrict,port-forwarding` (no shell); how to remove that line afterwards. State that this test key has no passphrase and is removed after the test. Get the Pi's host key from this PC's existing `known_hosts` entry, which the working tunnel already trusts.
- [ ] **Step 2: Write the probe.** A throwaway core with a mixed port on a free loopback port: proxy `PI-DIRECT` of type `ssh` (server `192.168.1.10`, port 22, the account the tunnel uses, `private-key` path, `host-key` list); proxy `PI-WARP` of type `socks5` at `127.0.0.1:1081` with `dialer-proxy: PI-DIRECT`. Field names confirmed against the official docs for this core version first.
- [ ] **Step 3: Checks.** For each route: Cloudflare trace gives `warp=off` / `warp=on` (print only that line). Ten opens of new connections and ten requests on a kept connection, median ms, compared with the same through ports 1080 / 1082. Twenty parallel requests all succeed. A deliberately wrong `--host-key` → every request fails. After the owner restarts the Pi's SSH service (their choice), requests work again within 30 s without restarting the core.
- [ ] **Step 4: Judge.** PASS = right WARP results, wrong key refused, parallel all succeed, medians within 20% or 10 ms of today's (whichever is larger), and reconnect works (or NOT RUN if the owner skips it). A slower result is shown to the owner as numbers.
- [ ] **Step 5: Owner removes** the test key line from the Pi and deletes the test key, unless they choose to keep it. **Checkpoint.**

### Task 4: Blocking, and always getting back (admin, run by the owner)

**Question:** Can Droxy's own Windows Filtering Platform rules block traffic outside the allowed paths, stay when the program dies, and always be removable?

**Files:** Create `experiments/tun/e4/Wfp.cs` (shared calls), `Block.cs`, `Unblock.cs`, `README.md`.

**Interfaces — Produces** (Task 5 uses these):
- Fixed provider and sublayer GUIDs in `Wfp.cs`; every filter carries both, so removal finds all of them and nothing else.
- `Unblock.exe`: deletes every filter of Droxy's provider, then the sublayer and provider; prints the count; exit 0 also when there is nothing.
- `Block.exe --mode dynamic|static --seconds N --allow-program PATH... --allow-cidr CIDR...`

Filters at `ALE_AUTH_CONNECT` V4 and V6 in a high-weight sublayer: permit loopback, the listed ranges, DHCP and DHCPv6, and listed programs; block everything else.

- [ ] **Step 1: Write `Unblock.cs` first.** Owner builds it and runs it on a clean PC. Expected: `removed 0 filters`, exit 0. Run it twice.
- [ ] **Step 2: Write the guards** in `Block.cs`: refuse to run if a VPN or proxy TUN adapter carries the default route, or if `Unblock.exe` is not beside it; `--seconds` at most 120 in this experiment; print the rules and the recovery steps, and wait for the owner to type `BLOCK`.
- [ ] **Step 3: README, to keep on screen or on a phone:** (1) run `Unblock.exe` as administrator; (2) restart Windows. The owner reads it before any block.
- [ ] **Step 4: Dynamic mode first** (Windows removes these rules when the program ends), 60 s, allowing the home network only. Expected: a normal request to the internet fails; a test program bound to the real network adapter also fails; the home network and the Pi answer; after closing the window the internet works.
- [ ] **Step 5: Dynamic mode, killed:** end the process from Task Manager. Internet returns.
- [ ] **Step 6: Static, non-boot-persistent mode.** `Block.exe` first starts a separate elevated timer process that runs `Unblock.exe` after N seconds. Kill `Block.exe`: still blocked. Run `Unblock.exe`: online. Repeat and let the timer do it. Repeat and **restart Windows**: online, and `Unblock.exe` reports 0.
- [ ] **Step 7: Edges:** a connection opened before blocking (record whether it keeps working: this decides whether the service must close old connections); one sleep and wake; one switch of network adapter state, only if the owner agrees.
- [ ] **Step 8: Judge and checkpoint.** PASS needs steps 1–6. Any case where only luck restored the internet = FAIL.

### Task 5: TUN, DNS and leaks together (admin, run by the owner; after Task 4 passes)

**Question:** With a `gvisor` TUN core, the blocks and the design's DNS settings, does anything leak, and does the core open a listening port?

**Files:** Create `experiments/tun/e5/tun_config.py` (writes the config), `experiments/tun/e5/checks.ps1`, `README.md`. Test: `experiments/tun/e5/test_tun_config.py`.

**Interfaces:** `tun_config.build(core_path: str, route: dict, direct_programs: list[str], home_cidrs: list[str]) -> dict`.

- [ ] **Step 1: Failing tests** for `build`: stack is `gvisor`; no `mixed-port`, `port`, `socks-port`, `external-controller` or DNS `listen`; `auto-route` and `strict-route` true; device `Droxy`; DNS in fake-ip mode with real lookups only through the route, apart from one stated bootstrap entry; the last two rules are the UDP rule for a route without UDP and `MATCH`.
- [ ] **Step 2: Implement and pass** (`python -B experiments\tun\e5\test_tun_config.py`). Confirm every option name against the official docs for this core version.
- [ ] **Step 3: Write `checks.ps1`.** It starts the same timed `Unblock.exe` net as Task 4 and stops the core after 120 s whatever happens. It records: listening ports and pipes **owned by the test core's process**; a packet capture with Windows' built-in `pktmon` on the physical adapter for ports 53 and 853 while it runs lookups from another program, to the router, the Pi and a public resolver, over UDP and TCP, IPv4 and IPv6; the same for the core's own lookups; a request from a program bound to the physical adapter; a UDP packet over a route without UDP; the WARP trace. Captures are deleted after the counts are taken.
- [ ] **Step 4: System-account check:** the same core started as the system account with the pipe restricted to it: a system client opens it, the owner's normal client is denied. If this needs a temporary scheduled task, the script shows it, the owner confirms it, and `finally` removes it.
- [ ] **Step 5: Owner runs it** with Clash Verge's TUN and the VPN off.
- [ ] **Step 6: Judge.** PASS: no listening port; no port 53 or 853 packet to the router, Pi or public resolver on the physical adapter except the stated bootstrap; bound program blocked; UDP not sent direct; IPv6 carried or blocked; `warp=on`; internet and adapter normal afterwards. List any home-network names that stopped resolving.
- [ ] **Step 7: Clean up:** owner removes `C:\Program Files\DroxyTest\`; `Unblock.exe` reports 0 first. **Checkpoint.**

### Task 6: Decide

- [ ] **Step 1:** Summarise `RESULTS.md` for the owner in plain words: what passed, failed or was not run, and what each failure changes.
- [ ] **Step 2:** Update the design, `docs/DOCUMENTATION.md` and `repo_map.md` with the results. A changed design needs the owner's approval before the service is planned.
