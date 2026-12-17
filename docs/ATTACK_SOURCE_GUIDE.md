# Attack source: routing guide for authorised tests

Applies to scoped, authorised work only: a signed engagement scope or local CTF/lab practice.
Hydroxy picks where test traffic leaves from. Parrhesia's pentest tool server (`tools/redteam`)
runs the tools, usually inside the Kali VM.

## The four modes

| Mode | Traffic leaves from | Use it when |
|---|---|---|
| `home` | The host PC, with whatever NIC / SYS PRX state it already has | Quick checks from your own connection. No VM. |
| `vm` | The Kali VM, mirroring the host's route | Normal tool runs. The VM follows the same chain as the host. |
| `vm_proxy_chain` | The Kali VM, with the host full tunnel (NIC / Everywhere) confirmed on | Testing through the whole tunnel. It refuses if NIC is off. It never starts NIC itself, because NIC's one-time Windows elevation needs a person's click. |
| `vm_proxy_chain_spoofed` | As above, plus a named persona applied inside the VM | When the source identity must be fixed and repeatable. A persona sets MAC, hostname, timezone, locale and browser User-Agent together, with the same values every time its name is used. |

Hydroxy talks to Parrhesia only over `http://127.0.0.1:8888` (`/atlas/persona*`). Nothing in
`tools/redteam` is changed by Hydroxy.

## Switches in the control bar

- **NIC**: the full-tunnel network path.
- **SYS PRX**: the system SSH proxy link. Quit switches it off. On the next start Hydroxy asks
  once whether to switch it back on. Cancel is remembered, so it does not ask again on every
  launch.
- **VM**: the Kali VM.

## Test checklist (run each, record PASS / FAIL, keep screenshots)

1. **From home.** Mode `home`. Check the observed public IP is the host's normal one.
2. **Through the VM.** Mode `vm`. In the VM, check the egress IP equals what the host route gives.
3. **Through the whole tunnel.** NIC on, mode `vm_proxy_chain`. The egress IP from inside the VM
   must be the tunnel exit, not the home IP. If NIC is off the mode must refuse. That refusal is
   the correct result.
4. **Spoofed.** Mode `vm_proxy_chain_spoofed` with a persona. Inside the VM check
   `ip link` (MAC), `hostname`, `timedatectl`, `locale`, and the browser User-Agent. Apply the
   same persona again and confirm identical values.
5. **Back to normal.** Set mode `home`, NIC off, and confirm direct internet.

## Known problems at time of writing (2026-12-18)

- Kali Guest Additions are not working (the version property is unset). Fix inside the VM:
  `sudo apt-get install -y linux-image-amd64 linux-headers-amd64`, then
  `sudo /sbin/rcvboxadd setup`, then reboot and verify
  `VBoxManage guestproperty get KaliVM "/VirtualBox/GuestAdd/Version"`.
- Starting KaliVM from its saved state froze the guest. Cold boot it (power off, then start).
- The IED dashboard hangs on "Initializing IED..." until
  `src/features/ctf/firebase-applet-config.json` holds real values.

## Not yet tested

Steps 2 to 4 have not been run end to end on the real VM. Do not treat this guide as proof
that they pass.

## GUI test results, 2026-12-18 (real app, VM powered off)

| Control | Result |
|---|---|
| Home PC | PASS. Dialog "Now: home". VirtualBox `cableconnected1="off"`. |
| VM | PASS. Dialog "Now: vm". `cableconnected1="on"`. |
| VM + Proxy Chain (NIC off) | PASS. Refuses with a clear message, does not turn NIC on, source stays VM. |
| VM + Proxy Chain + Persona... | Picker opens and lists personas from Parrhesia's tool server. Applying one was NOT tested: it needs a running VM. |
| Overview: Test from this PC | PASS. Shows ping, TCP, DNS and trace lines. |
| VM switch with VM off | PASS after fix (uses `modifyvm --cableconnected1`). |
