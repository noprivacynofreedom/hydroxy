# Raspberry Pi report

2 December 2026. No logins, secrets, outside addresses or public IPs are recorded here.

## 1. What has been done on the Pi

Everything below was run by the owner, from commands written here, or read-only over SSH by Hydroxy's tests.

| When | What | Changed anything? |
|---|---|---|
| Audit step 1 | Listening ports, SSH settings, firewall state, pending updates, enabled services, interfaces and routes | No (read-only) |
| Audit step 2 | Relay agent command line (secret hidden), database users and bind address, VNC config, the leftover tunnel device, Shadowsocks settings, firewall chains, failed SSH logins in 7 days, owners of two listening ports | No (read-only) |
| Hydroxy tests over SSH | Ping to the Pi's router and to the internet, DNS lookup, "is the Pi's link toward its router inside WARP" (yes, warp=on), and the Pi's own plain exit | No (fixed read-only commands) |
| Interim firewall rule | A new table `inet droxy` with one chain: port 3306 accepted only from the CS2 server's address and from the Pi itself, dropped from everyone else (IPv4 and IPv6). A timer was set to delete the table after 10 minutes | **Yes, temporary.** The timer has most likely fired by now. Check with `sudo nft list table inet droxy`. If it says "No such file", the database is open again |

Not done: no packages installed or upgraded, no SSH, database, VNC, Pi-hole or Shadowsocks setting changed, no WireGuard set up, no firewall made permanent.

### Done on 2 December 2026 (evening)

- Router read (HG659b): one port forward for the database to the Pi, firewall Low, DMZ off, DDNS off. WAN address is in the ISP shared range.
- Database port 3306 locked by a permanent nftables rule (`doxy-db-lock.service`, enabled): only the CS2 host and the Pi itself. Interim timer cancelled.
- MariaDB TLS enabled (`have_ssl` YES, TLS 1.2 and 1.3). Not forced yet: the CS2 plugin must be confirmed to use it first.
- Old services stopped and disabled (undo list in the Pi home folder): Magic Mirror (files kept, not running), lightdm, wayvnc (VNC port closed), CUPS, Avahi, Bluetooth, test units. Leftover tun0 removed. Dead Windows backup lines removed from cron.
- Tried DNS-over-TLS through unbound: Pi-hole does not use unbound (its upstreams are plain public resolvers), and unbound refused local queries, so the change was reverted. Still open.

## 2. Verified good

- SSH: key login only, passwords off, root login off, no failed logins in the past week.
- fail2ban and CrowdSec are running.
- Wi-Fi is down. Shadowsocks listens on loopback only, with a modern cipher.
- Hydroxy's route through the Pi is inside WARP (warp=on from the Pi's own WARP proxy).
- DNS for the house comes from Pi-hole; the router handles DHCP.

## 3. Findings, by priority

### Urgent
1. **Database open to every address.** It listens on all interfaces and has a user that may connect from any address, plus one entry for the CS2 server. It is a hosted game panel, so a tunnel on that side is not possible. Whether the internet can reach it depends on the router (see 4).
2. **Remote desktop (VNC) on all interfaces, probably without a password or encryption.** Anything on the home network can try it.
3. **No host firewall.** Every chain accepts. CrowdSec and Tailscale add their own chains, but nothing blocks by default.

### High
4. **Relay agent (playit).** It publishes services from the Pi to the public internet. Its dashboard lists which ones. Its secret is on the command line, readable by any account on the Pi. Treat that secret as exposed and rotate it.
5. **Pending updates**, including a browser six major versions behind, CrowdSec, the WARP client and CUPS. No automatic updates are set up.
6. **Web and app ports on all interfaces:** the Pi-hole page on 80 and 443 (intended), and two more (a MagicMirror server and a stats script) that should be reachable from the LAN only.

### Medium
7. **SSH settings:** X11 forwarding on, six attempts allowed. Set to off and three.
8. **Household DNS is readable.** Pi-hole's resolver asks the internet in plain text, so the router and the internet provider can see every name looked up in the house.
9. **The Pi's own traffic (updates, DNS recursion) is not inside WARP.** Only Hydroxy's route is. This is normal, but it is not "everything from the Pi to the router is encrypted".
10. **Leftover tunnel device `tun0`**, down, nothing uses it.
11. **CUPS, Avahi and Bluetooth** are enabled. Disable what you do not use.

## 4. What needs doing, in order

**A. Router (you log in, Hydroxy reads).** Open the router's Port Forwarding, UPnP, DMZ and firewall pages. Look for forwards to the Pi on 3306, 5900, 22, 80, 443. This decides how urgent items 1 and 2 are.

**B. Database (after A).**
1. Confirm the CS2 skins still work with the interim rule, then make the rule permanent: a small file and a systemd unit that load the same rule at boot, and stop the timer.
2. Turn on TLS in MariaDB (certificate and key in a root-owned folder, TLS 1.2 or 1.3 only). Restart is brief.
3. Check whether the CS2 plugin can connect with TLS. If yes, set the database user to require SSL. If no, keep the address lock and say so plainly.
4. Rename the "any address" database user so it can be put back, then delete it after a week.
5. Look for connections from unknown addresses in the database log. If any exist, change the database password and the CS2 plugin's copy of it.

**C. Remote desktop.** Either set a password and TLS, or bind it to localhost and use it through SSH. Tell me which you use it for.

**D. Host firewall.** A second nftables table that allows the LAN to reach only the ports meant for it (SSH, DNS, Pi-hole web, Syncthing, VNC if kept), allows loopback, Tailscale and established connections, and drops the rest. Start with a 10-minute auto-remove timer, as before. It must be tested against CrowdSec.

**E. Relay agent.** List its tunnels on its dashboard. Remove any you do not recognise. Rotate the secret and move it out of the command line.

**F. SSH.** Drop-in file: no X11, no agent forwarding, three tries, 20-second login window. Test from a second window before closing the first.

**G. Updates.** `apt full-upgrade`, then check what needs a restart. Turn on unattended security updates.

**H. DNS.** Point Pi-hole's resolver at an encrypted upstream (DNS over TLS or HTTPS) so the router and provider cannot read the house's lookups. Do it when nobody needs the internet, with the old setting kept for a quick undo.

**I. Tidy.** Remove or document `tun0`. Disable CUPS, Avahi and Bluetooth if unused. Bind the MagicMirror and stats ports to the LAN.

**J. WireGuard from this PC to the Pi (for UDP).** Server key on the Pi, PC key made by the service, a new interface that does not touch Pi-hole or the default route, port open to the LAN only. Shadowsocks stays as a second route.

**K. Prove it.** Run the per-point tests again (PC, Pi, UDP/WebRTC), then a capture on the Pi's router-facing side to confirm Hydroxy's traffic there is unreadable. This is the only way to claim "encrypted from the Pi to the router".

## 5. Rules kept

Nothing on the Pi changes without the owner running or approving it. Hydroxy only runs the fixed read-only tests. No secrets are printed or saved. The Pi's login name is kept in the local, git-ignored `config.json` only.
