# Pi tunnel switch (WireGuard to the Pi) in Hydroxy

## Intent
One switch in Hydroxy sends the whole PC through the Pi (Pi > Oracle > Mullvad). The existing TUN mode stays as the
other option. No leaks: if the Pi stops answering, internet is blocked until it returns or the switch is turned off.

## Approaches
1. WireGuard to the Pi (chosen as the default): little code, works on Windows and Linux; no per-app exceptions.
2. Shared mihomo TUN with a blocker per system (kept as the other option): per-app rules; more code and testing.

## Decisions (owner approved)
- Hydroxy launches `tools/pc/doxy-wg.ps1 up|down` through one Windows administrator prompt, with no visible window.
- Fail-closed is the default. `-FailOpen` restores the old behaviour.
- Only one of Pi tunnel and TUN at a time: each refuses while the other is on.
- Turning the Pi tunnel on disconnects the Mullvad app and turns the Windows proxy off; both come back when it is off.
- The switch says ON only when the tunnel service runs and 10.10.0.1 answers.

## Not in this step
Linux port (Python + wg-quick + firewall rules; no Go), map changes.

## Known limit
The script lives in a folder the owner can write to, so another program running as the owner could change it before
the administrator prompt. Running it by hand has the same limit.
