# Code review notes

Date: December 2026. Base: branch `projects` at commit `c8e43e0`.

## Scope

The review covered the Python package in `src/hydroxy` (about 25,000 lines), its tests, the tunnel scripts for Linux and Windows, the Linux installer and the release tooling, and the Rust service in `tun/` (1,653 lines).

`home.py`, `scene.py`, `layouts.py`, `ui.py` and `routemap.py` were read around the findings listed here, not line by line. Nothing ran on Windows and nothing ran as root. Every finding below says what backs it: a test, a measurement, or reading the code.

## What is solid

- No `shell=True`, `eval`, `exec`, `pickle` or unsafe YAML loading anywhere in the package.
- The controller of the core gets a new secret on every start and listens on `127.0.0.1` only.
- Server names and addresses are validated before they reach the core's configuration.
- Every HTTPS request verifies the peer certificate. None of them turns it off.
- The `tun` crate is careful. Windows Filtering Platform rules are applied in one transaction, a watchdog counts them every five seconds, the core runs inside a job object that ends it with the service, and the service accepts only start, stop and interrogate. Its settings parser works from a fixed list of fields per server type.
- Cyclomatic complexity averages 5.2 over 1,014 functions.

## Pull requests

The branches are stacked: each one starts from the previous one, so they can be merged in order.

| PR | Branch | Subject |
|---|---|---|
| #1 | `linux-tests-and-ci` | Run the test suite on Linux and in CI |
| #2 | `linux-desktop-fixes` | Fix the desktop behavior on Linux: scale, quit, signals and proxy |
| #3 | `linux-tunnel-hardening` | Harden the Linux tunnel script: root owned copy, safe log, no config hooks |
| #4 | `core-lifecycle-fixes` | Fix the core's lifecycle: secrets on disk, the log thread, the start path |
| #5 | `review-small-fixes` | Small fixes from the review |

On Linux the suite went from 919 tests with 11 failures to 1,029 tests with none. Each fix came with a test that was checked by putting the defect back and watching the test fail.

## What the pull requests fix

### Tests and CI (#1)

- Three `wgpc` tests did not say which platform they meant, and eight layout tests depended on the point scale of the screen. Both are fixed, and the Linux branch of `wgpc.read` now has tests.
- Nothing ran the suite anywhere. `.github/workflows/tests.yml` runs it on Windows and on Ubuntu under Xvfb, and runs clippy on the `tun` crate for the Windows target.
- The script tests that need `nft` are skipped when `nft` cannot talk to the kernel, which is the case on a hosted runner.

### Linux desktop (#2)

- **Point scale.** The canvas is drawn in fixed pixels and fonts are sized in points. Tk takes its point scale from the X server, and on a desk with monitors of different size that is not the scale the desktop uses. On a 143 dpi session every label came out 1.5 times larger than the layout expects. Hydroxy now follows `Xft.dpi`, or 96 when the desktop does not define one.
- **Monospace face.** `Consolas` does not exist on Linux. The logs and the map use `DejaVu Sans Mono` there.
- **Quit with the tunnel up** raised `AttributeError`. On Linux Quit now asks, takes the tunnel down through `pkexec`, waits for it, and exits.
- **The Ports tab** raised on Linux. It now says that port blocks use Windows Firewall.
- **Signals.** `SIGTERM`, `SIGINT` and `SIGHUP` end Hydroxy through its clean exit, and on Linux the core is told to end when Hydroxy ends (`PR_SET_PDEATHSIG`). Before, a session close left the core running with its port.
- **System proxy.** The switch claimed to be on, on desktops that ignore the GNOME proxy setting such as LXQt, KDE and XFCE. Hydroxy now says to set the proxy by hand there, which is what the README already documented.
- SSH windows can also open in qterminal, alacritty and kitty.

### Linux tunnel script (#3)

The script runs as root through `pkexec`. Three things around it let a normal user get root:

- It wrote its log with `>>` and ran `chown` on a file in the user's home folder. Both follow symbolic links, so a link to a system file made root append a line to it and hand its ownership to the user.
- The script came from a folder the user can write, so it could be changed between the content check and the password prompt.
- A WireGuard config with `PreUp`, `PostUp`, `PreDown` or `PostDown` lines passed the checks, and `wg-quick` runs those lines as root.

Now the log can only live below `/var/log/hydroxy`, created by root and never chowned. Hydroxy prefers a copy of the script in `/usr/libexec/hydroxy` when root owns it and nobody else can write it. The Linux installer puts it there as an optional step. Configs with hook lines are refused, at import and in the script, without regard to case because `wg-quick` reads keys that way. A new config is checked before it replaces the installed one.

The nftables rules and the kill switch logic are unchanged.

### Core lifecycle (#4)

Hydroxy writes the core's configuration to disk, and that file can hold VPN keys.

- When the core had already exited, `stop()` returned before wiping the file. A failed config test left it too, and a config built from a user profile was never marked as holding keys. All three wipe it now, and so does a start that is cancelled while the config is being tested.
- If `core.log` could not be opened or written, the reader thread died and the core blocked once its pipe was full, while the window still said it was running. The reader keeps draining the output whatever happens to the file.
- The core's config test is a subprocess with a timeout of 60 seconds and ran on the window's thread. `CoreManager.start()` is now `prepare()` plus `launch()`: the window runs the first in the background and the second on its own thread, so the process is still started on the thread that runs the main loop.
- A `config.json` that was half written or corrupt stopped Hydroxy before any window appeared, with no message. It is written through a temporary file now, and when it cannot be read Hydroxy offers to rename it and start over.
- A profile with a YAML merge key or a `listen:` setting is refused. Both can bring back settings that Hydroxy removes.
- `redact()` also hides `auth_str` values and proxy links.
- `history.jsonl` is capped at 2000 lines, and a full disk no longer turns a finished action into an error.
- The WireGuard config copy is created with mode 0600 from the start on POSIX.

### Small fixes (#5)

- `scene.positions` divided by zero with one node in the row, or with two split one above and one below. No state reaches that today.
- A saved file with the wrong shape raised `AttributeError` in three loaders. The callers do not catch that one. They raise `ValueError` now.
- `startup` did not recognise an old Hydroxy started as `python -m hydroxy`.
- `routercheck._get` followed a redirect out of the private address range. It refuses those now.
- The exit checks honored `http_proxy` and `https_proxy`, so with such a variable pointing at Hydroxy the check measured the proxy's own path.
- `system._run` decoded command output with the system's code page.
- In `tun/`: `load()` checks the service's own executable against the manifest, `allow-pc` does not go on when the service's process cannot be found, the chunked reader uses `checked_add`, and `risky_programs` reports programs under `C:\Windows\Temp` and `C:\Windows\Tasks`. The crate's unit tests run in CI now.

## Left open

These are decisions for the maintainer, or things that could not be tested here.

- **Remote DNS switch for socks5 hops** (`hops.py`, `hop["remote_dns"]`). The switch is saved and shown but `compile_proxies` never reads it. Either apply it or remove the switch.
- **The kill switch and bridged networks** (`tools/pc/hydroxy-wg.sh`, the `vm_out` and `vm_in` rules). Traffic leaves through any interface named `br-*`, `docker*`, `virbr*` and similar, so a computer whose uplink has such a name is not blocked. The `fwd` chain still stops guests from reaching the Internet, which is why this is low. A condition on the uplink name on those lines would close it. It was not changed because nftables cannot be exercised here.
- **The state of the tunnel does not look at the kill switch** (`wgpc.read` on Linux). "On" means the interface exists and the gateway answers. Reading the nft table needs root, so the switch cannot tell whether the rules are still loaded.
- **`down` still runs `wg-quick down` on whatever config is installed.** Hooks installed before the hardening would run once. A config with old hooks has to be removed from `/etc/wireguard/hydroxy.conf` by hand.
- **`proxy_on_start` is on by default** (`state.py`). Every start turns the system proxy on without asking. The footer says that Hydroxy sends nothing until a button is pressed, while the automatic group checks every 30 seconds.
- **Split tunnel of the VPN app only accepts `.exe` paths** (`vpn.py`), so it cannot be used on Linux, the only platform where that feature exists.
- **Server scripts in `tools/homerelay` and `tools/exitrelay`.** Read, not run. A temporary key is written to a fixed path under `/tmp` before its mode is lowered. The safety timer of `harden-exitrelay.sh` flushes the whole ruleset, which also removes a kill switch installed in the same window. Values read from a client file are not validated before they reach a config.
- **TUN mode does not protect during boot on Windows.** The service starts on demand and its rules are not persistent, by design. Worth a line in the user guide.
- **Secrets that `redact()` does not know.** Keys written as `private_key`, `pre_shared_key` or `obfs_password`, and links with the `ssr://`, `hy2://` and `tuic://` schemes, are not hidden in log lines.
- **Two paths still leave a config with keys on disk until the next stop.** `supervise()` gives up after five restarts, and `force_stop()` does not wipe.
- **`routercheck._get` still honors proxy variables** from the environment. Only the exit checks were changed.
- **A kill switch file that holds a list** (`killswitch.get_state` with `[]`) now raises `ValueError`. Reading it as off would keep the Status tab working through a corrupted file.
- **`allow-pc` also refuses when the service reports no process** after a stop that failed. `hydroxy-tun unblock` removes the rules in that case.
- **One clippy warning is left** in `tun/src/runner.rs` (`map_or` against `is_none_or`). `is_none_or` needs a newer compiler than everyone may have.
- **The old name is still around**: the User-Agent `doxy` in `livechain.py`, the `doxy-homerelay` service name kept for migration in `wgpc.py`, the `doxy-chain-` prefix in `chainmode.py`, and `droxy-tun` in `tun/src/common.rs`.
- **Quality, not bugs.** 657 of 1,014 functions have no docstring. 34 functions have a cyclomatic complexity above 20. The highest are `scene.build_state` (82, with 9 parameters) and `layouts.unified` (75, with 15 parameters).

## How to verify

```
cd src && python3 -m unittest discover -s tests
```

On Linux the run ends with `OK`. 42 tests are skipped by platform: TUN, the Windows tunnel service, DPAPI, `icacls` and the Windows process list.

On a Linux desktop above 96 dpi, start Hydroxy and check that the text of its window matches the size of the rest of the desktop. Before the fix every label was 1.5 times larger there.
