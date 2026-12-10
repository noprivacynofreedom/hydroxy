HYDROXY

Hydroxy routes your computer's connections through servers you own, and shows what each step can see.
It comes with no server, no account and no key. You need a gateway of your own: a small Linux box at home
(for example a home relay device) or a VPS, running WireGuard. The full guide is docs/SETUP.md in the source.

WORDS
  Gateway        your first hop (home box or VPS) running a WireGuard server
  NIC            a virtual network adapter. ON = every connection on this computer goes through
                 one encrypted WireGuard tunnel to your gateway, or is blocked
  System proxy   split routing: apps that follow the system proxy use your route; your rules send
                 some sites the normal way
  Relay, exit    optional hops after the gateway (for example a VPS and a VPN server)

NEEDS
  - Python 3.12 or newer, with tkinter
      Windows: https://www.python.org/downloads/  (tick "tcl/tk")
      Debian/Ubuntu: sudo apt install python3 python3-tk
  - The mihomo core (https://github.com/MetaCubeX/mihomo/releases): put mihomo.exe (Windows) or
    mihomo (Linux) in Hydroxy's "core" folder after installing, or install Clash Verge Rev, whose
    core Hydroxy finds by itself. On Linux also run:  chmod +x ~/.local/share/hydroxy/core/mihomo
  - For NIC:
      Windows: WireGuard for Windows (winget install WireGuard.WireGuard). For per-app view and
               block rules while NIC is on, also install Hydroxy's TUN service: in Hydroxy's
               folder run  tun\manage.ps1  from an ordinary PowerShell (it asks for admin rights).
      Linux:   sudo apt install wireguard-tools nftables resolvconf curl

INSTALL
  Windows: unzip, double-click Install.cmd.
           Hydroxy goes to %LOCALAPPDATA%\Programs\Hydroxy and gets a Desktop shortcut.
           SmartScreen may say the file is not signed: "More info", then "Run anyway".
  Linux:   unpack, run:  sh install.sh
           Hydroxy goes to ~/.local/share/hydroxy and appears in your applications menu.
  An older Doxy install is found: its settings come across.

FIRST RUN
  Hydroxy opens "Set up Hydroxy": your gateway's address, its SSH login, the gateway's address inside
  the tunnel (10.10.0.1 with setup-wireguard.sh) and this computer's WireGuard file. "Set it up for me"
  installs the WireGuard server on the gateway over SSH (you type the gateway's sudo password).
  Then: Overview > NIC ON, and Run full check.

WHAT IT CANNOT DO
  - A tunnel cannot stop an app sending data inside it; use the block list (Route tab) for that.
  - Bridged virtual machines skip any tunnel on this computer: Hydroxy cuts them off while NIC is on.
    Use NAT for VMs.
  - Hydroxy cannot promise there are no leaks. Use its tests, and a browser test such as
    https://browserleaks.com/webrtc

UNINSTALL
  Switch NIC off, quit Hydroxy, then delete its folder and the shortcut or menu entry
  (~/.local/share/applications/hydroxy.desktop on Linux).
