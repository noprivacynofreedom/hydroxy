# Hydroxy: install and first run

Hydroxy is the app on your computer. It comes with **no server, no account and no key**. You bring a gateway
you own; Hydroxy connects to it and shows what your connection is really doing.

## The words used in Hydroxy

| Word | What it is |
|---|---|
| **Gateway** | Your first hop: a small Linux box at home (for example a home relay device) or a VPS, running a WireGuard server. |
| **NIC** | A virtual network adapter: the WireGuard tunnel. While it is ON, every connection on this computer (every app, VMs on NAT, DNS, IPv6, inbound and outbound) goes through one encrypted WireGuard tunnel to your gateway, or is blocked. |
| **System proxy** | Split routing. Apps that follow the system proxy go through Hydroxy and your route; your rules send some sites the normal way. Apps that ignore the proxy are not covered. |
| **Route** | Where Hydroxy sends traffic: a WireGuard, Shadowsocks, VLESS/VMess, SOCKS5 or SSH proxy link, or a chain of them. |
| **SSH proxy link** | An encrypted SSH connection that carries proxy apps only. It is not a tunnel for the whole computer. |
| **Relay** | An optional server after the gateway (for example a VPS), usually reached over Shadowsocks. |
| **Exit** | Where your traffic meets the internet, for example a VPN server. Sites see this address. |
| **Cloudflare WARP** | Optional extra hop on the gateway. Off unless you add it. |

## What you need

- **Windows 10/11** or **Linux** (Debian, Ubuntu, Fedora, Arch and similar).
- **Python 3.12+** with tkinter.
  - Windows: <https://www.python.org/downloads/> (tick "tcl/tk").
  - Debian/Ubuntu: `sudo apt install python3 python3-tk`
- For **NIC** (the whole-computer WireGuard tunnel):
  - Windows: **WireGuard for Windows** (`winget install WireGuard.WireGuard`). Hydroxy asks for administrator rights when you switch NIC on or off.
  - Linux: `sudo apt install wireguard-tools nftables resolvconf curl` (or your distribution's packages). Hydroxy asks for your password with `pkexec`.
- For routes and the System proxy: the **mihomo** core (put `mihomo.exe` / `mihomo` in Hydroxy's `core` folder, or install Clash Verge Rev, whose core Hydroxy finds by itself).
- **A gateway you own.** Nothing can replace this step: Hydroxy does not come with a server.

## 1. Set up the gateway (once)

On the gateway (Debian, Ubuntu or Debian-based Linux), as root:

```
sudo bash tools/homerelay/setup-wireguard.sh
```

It installs WireGuard, creates the server and prints where it saved **this computer's WireGuard file**
(`hydroxy-pc.conf`). Copy that file to your computer (for example with `scp`). Keep it private: it holds a key.

Optional extra hops on the gateway: `tools/homerelay/setup-ss-exit.sh` (Shadowsocks to a relay server) and
`tools/exitrelay/*.sh` (relay server that exits through a WireGuard VPN, with a kill switch). See
[SERVER_SETUP.md](SERVER_SETUP.md).

With both extra hops in place, **Chain mode > nested** gives the full chain with NIC on:
this computer > gateway > relay > Mullvad entry > Mullvad exit > internet. HOP 3 takes any Mullvad WireGuard file (it gives the
gateway its own Mullvad key). Then press **Load servers** and pick the **Entry** and **Exit**, best at different
hosting companies, so no single Mullvad server sees both your relay's address and your traffic. Hydroxy changes the
gateway and the relay's firewall for you, checks the exit, and puts the old server back if the check fails. Every hop is your own: nothing in Hydroxy
points at anyone else's servers.

## 2. Install Hydroxy

- Windows: unpack the download, double-click `Install.cmd`. Hydroxy goes to `%LOCALAPPDATA%\Programs\Hydroxy`
  and gets a Desktop shortcut. Windows SmartScreen may warn that the file is not signed: choose "More info", "Run anyway".
- Linux: unpack, run `sh install.sh`. Hydroxy goes to `~/.local/share/hydroxy` and appears in your applications menu.

An older Doxy install is recognised: its settings and its WireGuard tunnel keep working.

## 3. First run

Hydroxy opens **Set up Hydroxy** the first time (later: Advanced > Settings > Run setup again):

1. **Gateway address**: its address on your home network, for example `192.168.1.10`.
2. **Gateway SSH login** (optional): only for setup and read-only checks.
3. **Gateway address inside the tunnel**: `10.10.0.1` if you used `setup-wireguard.sh`.
4. **Choose WireGuard file...**: pick `hydroxy-pc.conf`. Hydroxy accepts it only if it is a full tunnel
   (`AllowedIPs = 0.0.0.0/0`), has a `DNS` line and has one peer.
5. **Save**, then quit Hydroxy and open it again.

## 4. Turn NIC on

Overview > **NIC ON**. Hydroxy:

1. checks the gateway answers through a small test tunnel first (nothing changes if it does not);
2. switches the whole computer into the WireGuard tunnel, IPv6 and DNS included;
3. tests the internet through the tunnel, and undoes everything if that fails;
4. keeps a kill switch: if the gateway stops answering, traffic is **blocked, not leaked**, until it is back or you switch NIC off.

### What NIC covers

| Traffic | With NIC on |
|---|---|
| Every app, TCP and UDP (QUIC, games, updates, telemetry) | Through the tunnel. |
| DNS, DNS over HTTPS / TLS | Through the tunnel (DNS goes to the tunnel's DNS server). |
| IPv6 | Into the tunnel (`::/0` is added), or dropped there. Never around it. |
| Ping (ICMP) | Through the tunnel. |
| Inbound connections from outside | Blocked, except replies to your own connections. |
| Local discovery (mDNS, LLMNR, NetBIOS, SSDP) to your home network | Blocked while NIC is on. |
| WebRTC / STUN in browsers | Through the tunnel: sites see the exit address, not yours. |
| VMs on NAT (VirtualBox NAT, VMware NAT, Hyper-V Default Switch, WSL2, libvirt/KVM NAT, Docker) | Through the tunnel. |
| Bridged VMs | Cut off while NIC is on (they would skip any tunnel on this computer). On Windows a Hyper-V external switch stops NIC from starting: use the Default Switch or NAT. |

What a tunnel cannot do: stop an app from sending data **inside** it. Telemetry still goes out, just through your
chain. To block apps or sites, use the route rules (System proxy / route features).

## 5. Check it

Overview > **Run full check**, and Advanced > **Leaks**. From inside a VM, open <https://am.i.mullvad.net> or any
"what is my IP" page: it must show your exit, never your home address.

## Uninstall

Switch NIC off, quit Hydroxy, then delete its folder and the shortcut (Linux: `~/.local/share/applications/hydroxy.desktop`).
