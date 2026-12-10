# Pi WireGuard + Oracle relay: setup and leak checklist

Route being built: `PC (Hydroxy TUN) --WireGuard--> Pi --(WARP or home line)--> Internet`, then
`Pi --Shadowsocks-2022--> Oracle VM` (see [FINAL_ROUTE.md](FINAL_ROUTE.md)).

## A. Pi (tonight, step 1)
1. Copy `tools/pi/setup-wireguard.sh` to the Pi and run `sudo bash setup-wireguard.sh`.
   It picks the WARP interface if there is one (else the home line, and says so), sets MTU 1280, adds a kill switch
   (the PC's traffic can only leave through that one interface, never into your LAN), and limits the tunnel port to the LAN.
2. It writes `doxy-pc.conf` in the Pi user's home. On the PC: `scp pi@192.168.1.10:doxy-pc.conf .`, then on the Pi
   `shred -u doxy-pc.conf`. The file holds keys: never paste it into chat, a screenshot or the log.
3. Undo everything: `sudo bash setup-wireguard.sh --remove`.

## B. Hydroxy side (step 2): core WireGuard node
Hydroxy's core (mihomo) has a WireGuard outbound. From `doxy-pc.conf`:
```yaml
proxies:
  - name: PI-WG
    type: wireguard
    server: 192.168.1.10
    port: 51820
    ip: 10.10.0.2
    private-key: <PrivateKey from the file>
    public-key: <Peer PublicKey>
    pre-shared-key: <PresharedKey>
    udp: true
    mtu: 1280
    remote-dns-resolve: true
    dns: [1.1.1.1]
```
Rules: `192.168.1.10` must stay DIRECT (not through TUN) or the tunnel would try to carry itself.
Strict mode should treat this node as the only exit. The hop chain manager session owns the Route-tab editor for this.

## C. Oracle account and VM (you, in the browser)
- Sign up at cloud.oracle.com. The **home region cannot be changed later**: pick one near you.
- Create an Always Free VM: image **Ubuntu 24.04** (or 22.04), shape `VM.Standard.E2.1.Micro` (AMD) is the one that is
  usually in stock; the Ampere ARM one is often "out of capacity".
- **Confidential VM option** (owner's choice, 2 Dec 2026): tick "Confidential computing" in the instance's Security section.
  It encrypts the VM's memory so Oracle's host staff cannot read it, which suits a relay. It is **not Always Free**: it
  needs a paid AMD flex shape (E4/E5/E6 Flex, 1 OCPU / 8 GB is enough) and costs a few dollars a month, so set the budget
  alert first. It still cannot hide network metadata (Oracle sees which IPs talk to the VM). Use an **Ubuntu 24.04 (or
  22.04) image that supports it**; `harden-oracle.sh` runs unchanged on it.
- Paste your **public SSH key** at creation; never use a password login. Keep "Assign public IPv4" on.
- Create it, then **Networking > Reserved public IPs**: attach a reserved IP so the address never changes.

### Cloud-side firewall (the first of two walls; the VM script is the second)
In **Networking > VCN > Security Lists (or the VM's Network Security Group)**:
1. Delete the default `0.0.0.0/0 TCP 22` ingress rule.
2. Add ingress from `YOUR_HOME_IP/32`: TCP 22, TCP `SS_PORT`, UDP `SS_PORT`. (Your home IP: ifconfig.me from the PC.)
3. Leave egress open (the relay has to reach the internet).
If your ISP changes your home IP, update both walls. (Check: `curl ifconfig.me` from the PC.)

### Instance settings
- Instance details > Edit > **Require IMDSv2** (stops a metadata-stealing request from reading cloud credentials).
- Do not assign an IPv6 address to the VM or the VCN subnet unless you also mean to firewall it (the script drops it
  inbound anyway).
- Account: turn on MFA, set a **budget alert** at a few dollars, so a mistake cannot bill silently.

## D. On the Oracle VM
```
sudo bash harden-oracle.sh --home-ip YOUR_HOME_IP
```
It: keys-only SSH for one user, no root login, no forwarding; installs Shadowsocks-rust with a checksum check, cipher
`2022-blake3-aes-256-gcm`, UDP on, runs it as a locked-down service user with no logging; firewalls everything except
your home; turns on automatic security updates and clock sync (the 2022 cipher rejects a clock that is off).
It undoes its own firewall after 3 minutes unless you open a second SSH session and run
`sudo systemctl stop doxy-fw-revert.timer`. Client details: `sudo cat /root/doxy-ss-client.txt`.

## E. Where it can still leak (read this before trusting the chain)
| Place | Risk | Fix |
|---|---|---|
| Oracle DNS lookups | The relay resolves names for you in the clear until Mullvad is the exit | Fine for tonight; closed when the Mullvad stage is added |
| Oracle sees site names | After removing Shadowsocks it sees destinations | The inner Mullvad WireGuard layer (stage later) fixes this |
| Public IPv6 on the PC | v6 can skip a v4-only tunnel | Hydroxy TUN + strict mode; check with the leak test |
| Pi with no WARP interface | "WARP" is really your home line | The script says so; use `--upstream` |
| `DNS = 1.1.1.1` in the PC file | Cloudflare sees the lookups | Same as WARP; swap for the Pi's own resolver later |
| Home IP changes | You lock yourself out of Oracle | Reserved IP on Oracle side, update both firewalls |
| Leaked `doxy-pc.conf` / `doxy-ss-client.txt` | Anyone can use your tunnel | `shred -u` after copying; never paste |
| Clock skew | 2022 cipher refuses connections | chrony is installed by the script |
