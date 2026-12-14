"""Chain mode: switch the gateway > relay > Mullvad chain between two layouts.

Separate: the PC's traffic goes gateway > Shadowsocks > relay. Relay decrypts it (it can see the sites), then sends it
into its own Mullvad WireGuard tunnel. Two tunnels, one after the other.

Nested: the gateway runs its own Mullvad WireGuard tunnel (mv0) and sends those packets inside the Shadowsocks link to
relay. Relay only forwards Mullvad ciphertext to one Mullvad server and drops everything else, so it cannot see the
sites. The PC's DNS is forced to Mullvad's DNS inside mv0. If mv0 or the relay stops, the PC's traffic is blocked.

The work runs on the gateway and the relay over SSH, in a console window where you type the sudo passwords, like Route exit.
The scripts below are the only source; they are sent base64-encoded, so no value can carry another command.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from . import exitpick, mullvadlist

MODES = ("separate", "nested")
MULTIHOP_TIP = ("Any Mullvad WireGuard file works: it gives the gateway its own Mullvad key. Then pick the Entry and Exit "
                "below (recommended: at different hosting companies), so no single Mullvad server sees both your "
                "relay's address and your traffic.")
HOME_KEY_FILE = "doxy-mv.conf"          # name of the uploaded Mullvad file in the gateway user's home (shredded on install)

HOME_SCRIPT = r'''#!/bin/bash
# Hydroxy chain mode on the gateway. Runs as root.
#   install <mullvad.conf>  store the gateway's own Mullvad WireGuard key as mv0 (does not switch; the file is shredded)
#   endpoint                print "IP PORT" of the gateway's Mullvad server (also in /etc/doxy-mv-endpoint, no sudo needed)
#   server <pubkey> <ip> <port>  point mv0 at another Mullvad server (or entry ip + exit multihop port); keeps a backup
#   undo-server             put back the server from before the last "server"
#   nested                  PC traffic: wg0 > mv0 (Mullvad WireGuard on the gateway) > ss0 (Shadowsocks to the relay) > Mullvad
#   separate                PC traffic: wg0 > ss0 > relay, which decrypts and sends it into its own Mullvad tunnel
#   status | check          show the mode / run the gateway-side leak checks
# Only the PC's tunnel traffic (wg0) and mv0's own packets are touched. SSH and the gateway's own traffic are not.
set -eu
trap '' HUP
R=${HYDROXY_ROOT:-}
WG=$R/etc/wireguard
NFT=$WG/doxy-nft.rules
SAVED=$WG/doxy-nft.separate.rules
MV=$WG/mv0.conf
MODE_FILE=$R/etc/doxy-chain-mode
MARK=0x6e
NET=10.10.0.0/24
MVDNS=10.64.0.1
MTU=1280          # inner Mullvad layer; packets to the relay are then about 1390 bytes, under 1500
KEY_RE='^[A-Za-z0-9+/]{43}=$'

mode() { cat "$MODE_FILE" 2>/dev/null || echo separate; }

endpoint() {
  local e; e=$(sed -n 's/^Endpoint *= *//p' "$MV" | head -n 1 | tr -d '\r ')
  echo "${e%:*} ${e##*:}"
}

nested_rules() {   # the kill switch for nested mode, written in the same table wg0's PostUp loads
  local lan; lan=$(sed -n 's/.*ip saddr != \([0-9./]*\) drop.*/\1/p' "$SAVED" | head -n 1)
  [ -n "$lan" ] || { echo "Could not read the LAN range from the saved rules. Nothing changed."; exit 1; }
  cat <<EOF
table inet doxy_wg {
  chain input {
    type filter hook input priority -5; policy accept;
    meta nfproto ipv6 udp dport 51820 drop
    udp dport 51820 ip saddr != $lan drop
  }
  chain forward {
    type filter hook forward priority -5; policy accept;
    iifname "wg0" oifname "mv0" ip daddr $MVDNS meta l4proto { tcp, udp } th dport 53 accept
    iifname "wg0" ip daddr { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16 } drop
    iifname "wg0" oifname != "mv0" drop
    oifname "wg0" iifname != "mv0" drop
    oifname "mv0" tcp flags syn tcp option maxseg size set rt mtu
    iifname "mv0" tcp flags syn tcp option maxseg size set rt mtu
  }
  chain output {
    type filter hook output priority -5; policy accept;
    meta mark $MARK oifname != "ss0" drop
  }
  chain pre {
    type nat hook prerouting priority -100; policy accept;
    iifname "wg0" meta l4proto { tcp, udp } th dport 53 dnat ip to $MVDNS
  }
  chain post {
    type nat hook postrouting priority 100; policy accept;
    ip saddr $NET oifname "mv0" masquerade
  }
}
EOF
}

case "${1:-}" in
install)
  IN=${2:?give the Mullvad .conf path}
  [ -f "$IN" ] || { echo "No such file: $IN"; exit 1; }
  val() { sed -n "s/^$1[[:space:]]*=[[:space:]]*//p" "$IN" | head -n 1 | tr -d '\r'; }
  PRIV=$(val PrivateKey); PUB=$(val PublicKey); END=$(val Endpoint)
  ADDR=$(val Address | tr ',' '\n' | grep -v ':' | head -n 1 | tr -d ' ')
  echo "$PRIV" | grep -Eq "$KEY_RE" && echo "$PUB" | grep -Eq "$KEY_RE" || { echo "Keys in the file are not usable."; exit 1; }
  echo "$END" | grep -Eq '^[0-9]{1,3}(\.[0-9]{1,3}){3}:[0-9]{1,5}$' || { echo "Endpoint must be IPv4:port, got: $END"; exit 1; }
  echo "$ADDR" | grep -Eq '^[0-9.]+/32$' || { echo "Address must be an IPv4 /32, got: $ADDR"; exit 1; }
  SRC=${ADDR%/*}
  umask 077
  cat > "$MV" <<EOF
[Interface]
PrivateKey = $PRIV
Address = $ADDR
MTU = $MTU
Table = off
FwMark = $MARK
PostUp = sysctl -qw net.ipv4.conf.%i.rp_filter=2 net.ipv4.conf.ss0.rp_filter=2 || true; ip route replace default dev %i table 101; ip rule add fwmark $MARK lookup 100 priority 89; ip rule add iif wg0 lookup 101 priority 90; ip rule add from $SRC lookup 101 priority 91
PostDown = ip rule del priority 89; ip rule del priority 90; ip rule del priority 91; ip route flush table 101; true

[Peer]
PublicKey = $PUB
AllowedIPs = 0.0.0.0/0
Endpoint = $END
PersistentKeepalive = 25
EOF
  chmod 600 "$MV"
  echo "${END%:*} ${END##*:}" > "$R/etc/doxy-mv-endpoint"; chmod 644 "$R/etc/doxy-mv-endpoint"
  shred -u "$IN" 2>/dev/null || rm -f "$IN"
  case "${END##*:}" in 51820) HOPS="one server" ;; *) HOPS="multihop: entry $END, exit chosen by the port" ;; esac
  echo "Stored. Mullvad server for nested mode: $END ($HOPS). The file you copied over is deleted."
  ;;
server)
  PUB=${2:?pubkey}; IP=${3:?ip}; PORT=${4:?port}
  echo "$PUB" | grep -Eq "$KEY_RE" || { echo "Bad server key. Nothing changed."; exit 1; }
  echo "$IP" | grep -Eq '^[0-9]{1,3}(\.[0-9]{1,3}){3}$' && echo "$PORT" | grep -Eq '^[0-9]{1,5}$' \
    || { echo "Bad server address. Nothing changed."; exit 1; }
  [ -f "$MV" ] || { echo "The gateway has no Mullvad key yet. Pick the Mullvad file in Hydroxy first."; exit 1; }
  cp -p "$MV" "$MV.before"; cp -p "$R/etc/doxy-mv-endpoint" "$R/etc/doxy-mv-endpoint.before" 2>/dev/null || true
  sed -i -E "s#^Endpoint *=.*#Endpoint = $IP:$PORT#; s#^PublicKey *=.*#PublicKey = $PUB#" "$MV"
  echo "$IP $PORT" > "$R/etc/doxy-mv-endpoint"; chmod 644 "$R/etc/doxy-mv-endpoint"
  echo "Gateway Mullvad server set to $IP:$PORT (takes effect when nested mode starts)."
  ;;
undo-server)
  [ -f "$MV.before" ] || { echo "No earlier server saved. Nothing changed."; exit 0; }
  cp -p "$MV.before" "$MV"
  [ -f "$R/etc/doxy-mv-endpoint.before" ] && cp -p "$R/etc/doxy-mv-endpoint.before" "$R/etc/doxy-mv-endpoint"
  [ "$(mode)" = nested ] && systemctl restart wg-quick@mv0
  echo "Gateway: earlier Mullvad server put back: $(endpoint)"
  ;;
endpoint)
  [ -f "$MV" ] || { echo "NO-KEY"; exit 3; }
  endpoint
  ;;
nested)
  [ -f "$MV" ] || { echo "The gateway has no Mullvad key yet. Pick the Mullvad file in Hydroxy first."; exit 1; }
  [ -f "$NFT" ] || { echo "Run setup-wireguard.sh and setup-ss-exit.sh first."; exit 1; }
  ip link show ss0 >/dev/null 2>&1 || { echo "The relay tunnel ss0 is down. Nothing changed."; exit 1; }
  [ "$(mode)" = nested ] || cp -p "$NFT" "$SAVED"
  nested_rules > "$NFT.new"
  nft -c -f "$NFT.new" || { rm -f "$NFT.new"; echo "Rule check failed. Nothing changed."; exit 1; }
  # rules first: from here the PC's traffic may leave only through mv0
  nft delete table inet doxy_wg 2>/dev/null || true
  mv "$NFT.new" "$NFT"; nft -f "$NFT"
  echo nested > "$MODE_FILE"
  systemctl enable wg-quick@mv0 >/dev/null 2>&1
  systemctl restart wg-quick@mv0
  echo "Gateway: nested mode on."
  ;;
separate)
  systemctl disable --now wg-quick@mv0 >/dev/null 2>&1 || true
  if [ "$(mode)" = nested ] && [ -f "$SAVED" ]; then
    nft -c -f "$SAVED"
    nft delete table inet doxy_wg 2>/dev/null || true
    cp -p "$SAVED" "$NFT"; nft -f "$NFT"
  fi
  echo separate > "$MODE_FILE"
  echo "Gateway: separate mode on."
  ;;
status)
  echo "mode: $(mode)"
  if [ -f "$MV" ]; then echo "Gateway Mullvad server: $(endpoint)"; else echo "Gateway Mullvad key: not stored"; fi
  ;;
check)
  echo "mode: $(mode)"
  [ "$(mode)" = nested ] || { echo "Nested mode is off: nothing to check on the gateway."; exit 0; }
  SRC=$(sed -n 's/^Address *= *\([0-9.]*\).*/\1/p' "$MV" | head -n 1)
  fail=0
  # traffic first: a fresh mv0 only shakes hands when something is sent, so checking first gave a false FAIL
  out=$(curl -4 -s -m 12 --interface "$SRC" https://am.i.mullvad.net/json || true)
  for i in 1 2 3 4 5; do
    hs=$(wg show mv0 latest-handshakes 2>/dev/null | awk '{print $2}')
    [ "${hs:-0}" -gt 0 ] && break; sleep 1
  done
  age=$(( $(date +%s) - ${hs:-0} ))
  if [ "${hs:-0}" -gt 0 ] && [ "$age" -lt 200 ]; then echo "PASS mv0 handshake ${age}s ago"; else echo "FAIL mv0 has no recent handshake"; fail=1; fi
  if echo "$out" | grep -q '"mullvad_exit_ip": *true'; then
    echo "PASS gateway exit through mv0 is Mullvad: $(echo "$out" | sed -n 's/.*"ip": *"\([^"]*\)".*/\1/p')"
  else echo "FAIL gateway exit through mv0 is not Mullvad"; fail=1; fi
  if ip route get "$(endpoint | cut -d' ' -f1)" mark $MARK | grep -q 'dev ss0'; then echo "PASS Mullvad packets go into the relay (ss0), not the home line"
  else echo "FAIL Mullvad packets do not route into ss0"; fail=1; fi
  if nft list chain inet doxy_wg forward | grep -q 'iifname "wg0" oifname != "mv0" drop'; then echo "PASS kill switch: PC traffic can leave only by mv0"
  else echo "FAIL kill switch rule missing"; fail=1; fi
  if nft list chain inet doxy_wg output | grep -q 'oifname != "ss0" drop'; then echo "PASS kill switch: Mullvad packets can leave only by the relay"
  else echo "FAIL relay-only rule missing"; fail=1; fi
  if nft list chain inet doxy_wg pre | grep -q "dnat ip to $MVDNS"; then echo "PASS PC DNS is forced to Mullvad DNS ($MVDNS)"
  else echo "FAIL DNS redirect missing"; fail=1; fi
  echo "INFO ss0 MTU $(cat /sys/class/net/ss0/mtu 2>/dev/null) (needs 1400 or more), mv0 MTU $(cat /sys/class/net/mv0/mtu 2>/dev/null)"
  exit $fail
  ;;
*) echo "use: install FILE | server KEY IP PORT | undo-server | endpoint | nested | separate | status | check"; exit 2 ;;
esac
'''

EXITRELAY_SCRIPT = r'''#!/bin/bash
# Hydroxy chain mode on the relay server. Runs as root.
#   nested <ip> <port> [<ip2> <port2>]   the relay forwards ONLY the gateway's Mullvad WireGuard packets (UDP to
#                        ip:port, and ip2:port2 while the gateway changes server), from the relay's own address.
#                        It cannot see sites: it carries Mullvad ciphertext. Everything else is dropped.
#   separate             back to the setup from mullvad-exit.sh: the relay decrypts and sends traffic into its own
#                        Mullvad tunnel, with that tunnel's kill switch.
#   status
# SSH to the VM is not touched: only the relay user's outgoing packets are filtered.
set -eu
trap '' HUP
R=${HYDROXY_ROOT:-}
SS=$R/etc/shadowsocks/config.json
SAVED=$R/etc/shadowsocks/config.separate.json
NESTED_NFT=$R/etc/doxy-mv-nested.nft
DROPIN_DIR=$R/etc/systemd/system/doxy-mv-fw.service.d
DROPIN=$DROPIN_DIR/nested.conf
MODE_FILE=$R/etc/doxy-chain-mode
SEP_NFT=$R$(sed -n 's/^ExecStart=.*nft -f //p' "$R/etc/systemd/system/doxy-mv-fw.service" 2>/dev/null | head -n 1)

mode() { cat "$MODE_FILE" 2>/dev/null || echo separate; }
# the relay link in use (Shadowsocks or VLESS + Reality, see linktype.py); both run as the user ss on the same port
relay() { if [ "$(cat "$R/etc/doxy-link" 2>/dev/null)" = vless ]; then echo doxy-xray; else echo doxy-ss; fi; }

case "${1:-}" in
nested)
  IP=${2:?ip}; PORT=${3:?port}; IP2=${4:-$IP}; PORT2=${5:-$PORT}
  for v in "$IP" "$IP2"; do echo "$v" | grep -Eq '^[0-9]{1,3}(\.[0-9]{1,3}){3}$' || { echo "Bad endpoint. Nothing changed."; exit 1; }; done
  for v in "$PORT" "$PORT2"; do echo "$v" | grep -Eq '^[0-9]{1,5}$' || { echo "Bad endpoint. Nothing changed."; exit 1; }; done
  [ -f "$SS" ] || { echo "No relay here (run harden-exitrelay.sh). Nothing changed."; exit 1; }
  SSUID=$(id -u ss)
  [ "$(mode)" = nested ] || [ -f "$DROPIN" ] || cp -p "$SS" "$SAVED"
  cat > "$NESTED_NFT" <<EOF
table ip doxy_mv
delete table ip doxy_mv
table ip6 doxy_mv6
delete table ip6 doxy_mv6
table ip doxy_mv {
  chain guard_out {
    type filter hook output priority 0; policy accept;
    meta skuid $SSUID ip daddr $IP udp dport $PORT accept
    meta skuid $SSUID ip daddr $IP2 udp dport $PORT2 accept
    meta skuid $SSUID ct direction original oifname != "lo" drop
  }
}
table ip6 doxy_mv6 {
  chain guard_out {
    type filter hook output priority 0; policy accept;
    meta skuid $SSUID oifname != "lo" drop
  }
}
EOF
  nft -c -f "$NESTED_NFT" || { echo "Rule check failed. Nothing changed."; exit 1; }
  nft -f "$NESTED_NFT"
  mkdir -p "$DROPIN_DIR"
  printf '[Service]\nExecStart=\nExecStart=/usr/sbin/nft -f %s\n' "$NESTED_NFT" > "$DROPIN"
  # unbind the relay from the Mullvad tunnel address and drop the DNS setting: it now only forwards ciphertext
  python3 - "$SAVED" "$SS" <<'PY'
import json, sys
c = json.load(open(sys.argv[1])); c.pop("outbound_bind_addr", None); c.pop("dns", None)
json.dump(c, open(sys.argv[2], "w"), indent=2)
PY
  chown root:ss "$SS"; chmod 640 "$SS"
  echo nested > "$MODE_FILE"
  systemctl daemon-reload
  systemctl restart "$(relay)"
  echo -n "Relay: nested mode on. Relay service: "; systemctl is-active "$(relay)"
  ;;
separate)
  if [ "$(mode)" = nested ] || [ -f "$DROPIN" ]; then
    if [ -f "$SAVED" ]; then cp -p "$SAVED" "$SS"; fi
    rm -f "$DROPIN"
    systemctl daemon-reload
    if [ -f "$SEP_NFT" ]; then nft -f "$SEP_NFT"; fi
    systemctl restart "$(relay)"
  fi
  echo separate > "$MODE_FILE"
  echo -n "Relay: separate mode on. Relay service: "; systemctl is-active "$(relay)"
  ;;
status)
  echo "mode: $(mode)"
  ;;
*) echo "use: nested IP PORT | separate | status"; exit 2 ;;
esac
'''

# Runs on this PC in its own console window. argv[1] is a JSON file with the plan (a list of steps); it is deleted on read.
RUNNER = r'''
import json, os, re, subprocess, sys, urllib.request
# argv[1] is a file with the plan: the plan is too long for a Windows command line
with open(sys.argv[1], encoding="utf-8") as f:
    plan = json.load(f)
os.remove(sys.argv[1])
ok = True
stopped = False         # a step failed: from here only the steps marked only_if "failed" run (they undo)
endpoint = None
old_endpoint = None     # the first server read, so the relay can allow it while the gateway changes server
secrets = {}
SECRET_PATTERNS = {
    "vless": r"^HYDROXYVLESS [0-9a-f-]{36} [A-Za-z0-9_-]{43} [0-9a-f]{2,16} [A-Za-z0-9.-]{1,80}\s*$",
    "ss": r"^HYDROXYSS [0-9]{1,5} [a-z0-9-]{3,40} [A-Za-z0-9+/=]{16,100}\s*$",
}
for step in plan["steps"]:
    only = step.get("only_if")
    if (only == "ok" and not ok) or (only == "failed" and ok) or (stopped and only != "failed"):
        continue
    print("\n== " + step["title"] + " ==", flush=True)
    argv = [a.replace("{ENDPOINT}", endpoint or "").replace("{OLD_ENDPOINT}", old_endpoint or endpoint or "")
            for a in step["argv"]]
    if step.get("capture"):
        r = subprocess.run(argv, capture_output=True, text=True)
        m = re.search(r"^(\d{1,3}(?:\.\d{1,3}){3}) (\d{1,5})\s*$", r.stdout, re.M)
        if not m:
            print("Could not read the gateway's Mullvad server: " + (r.stdout + r.stderr).strip()[:200]); ok = False; stopped = True; continue
        endpoint = m.group(1) + " " + m.group(2)
        old_endpoint = old_endpoint or endpoint
        print("Gateway's Mullvad server: " + endpoint)
        continue
    if step.get("capture_secret"):
        # relay client keys: checked by a strict pattern, kept in memory only, never printed
        name = step["capture_secret"]
        r = subprocess.run(argv, capture_output=True, text=True)
        m = re.search(SECRET_PATTERNS[name], r.stdout, re.M)
        if not m:
            print("Could not read the relay's client keys."); ok = False; stopped = True; continue
        secrets[name] = m.group(0).strip()
        print("Read (not shown).")
        continue
    if step.get("stdin_secret"):
        code = subprocess.run(argv, input=secrets.get(step["stdin_secret"], "") + "\n", text=True).returncode
        if code != 0:
            print("This step failed (code %d)." % code); ok = False; stopped = True
        continue
    if step.get("pc_check"):
        try:
            unproxied = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with unproxied.open("https://am.i.mullvad.net/json", timeout=15) as resp:
                info = json.load(resp)
        except Exception as exc:
            print("FAIL this PC could not reach am.i.mullvad.net: %s" % exc); ok = False; continue
        ip, mv = info.get("ip"), info.get("mullvad_exit_ip")
        print(("PASS" if mv else "FAIL") + " this PC exits from %s (Mullvad: %s, server: %s)" % (ip, mv, info.get("mullvad_exit_ip_hostname")))
        if ip == plan.get("relay_ip"):
            print("FAIL the exit is the relay's own address"); ok = False
        ok = ok and bool(mv)
        try:
            out = subprocess.run(["nslookup", "-type=txt", "o-o.myaddr.l.google.com"], capture_output=True, text=True, timeout=20).stdout
            seen = re.findall(r'"(\d{1,3}(?:\.\d{1,3}){3})"', out)
            if seen:
                bad = plan.get("relay_ip") in seen
                print(("FAIL" if bad else "PASS") + " DNS: Google saw your lookup come from %s (should be a Mullvad address, not your home or the relay)" % ", ".join(seen))
                ok = ok and not bad
            else:
                print("INFO DNS: could not read which resolver asked (nslookup gave no address)")
        except Exception as exc:
            print("INFO DNS check skipped: %s" % exc)
        continue
    code = subprocess.run(argv).returncode
    if code != 0:
        print("This step failed (code %d)." % code)
        ok = False
        if step.get("stop_on_fail", True):
            stopped = True
print("\nRESULT: " + ("PASS" if ok else "FAIL"))
input("\nPress Enter to close. ")
'''

_LOGIN = exitpick._TARGET


def check_login(text: str, what: str) -> str:
    text = text.strip()
    if not _LOGIN.fullmatch(text) or text.startswith("USER@"):
        raise ValueError(f"Type the {what} login as name@address, for example admin@192.168.1.10")
    return text


def remote(script: str, *args: str) -> str:
    """The shell line for the remote side: the script goes over base64, the arguments are checked plain words."""
    for a in args:
        if not re.fullmatch(r"[A-Za-z0-9._~/+=-]+", a):
            raise ValueError(f"Refused argument: {a!r}")
    packed = base64.b64encode(script.encode()).decode()
    return f'f=$(mktemp) && echo {packed} | base64 -d > "$f" && sudo bash "$f" {" ".join(args)}; c=$?; rm -f "$f"; exit $c'


def relay_ip(login: str) -> str | None:
    host = login.split("@", 1)[1]
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None


def plan(mode: str, homerelay: str, relay: str, key_file: str | None, ssh: str = "ssh", scp: str = "scp",
         link: str | None = None, sni: str = "", new_relay: bool = False,
         server: tuple[str, str, int] | None = None) -> dict:
    """The steps for one switch. Order keeps the chain closed: nested sets the relay first, separate the gateway first.
    new_relay first moves the gateway's link to this relay (HOP 2 switch); with link set, the link type is changed next."""
    from . import linktype
    if mode not in MODES:
        raise ValueError("Pick Separate or Nested.")
    homerelay, relay = check_login(homerelay, "Gateway"), check_login(relay, "relay")
    steps = linktype.relay_plan(homerelay, relay, ssh) if new_relay else []
    steps += linktype.plan(link, homerelay, relay, sni, ssh) if link else []
    if mode == "nested":
        if key_file:
            if not Path(key_file).is_file():
                raise ValueError("The Mullvad file was not found.")
            steps += [{"title": "Copy the gateway's Mullvad file to the gateway", "argv": [scp, key_file, f"{homerelay}:{HOME_KEY_FILE}"]},
                      {"title": "Store the gateway's Mullvad key (sudo on the gateway)",
                       "argv": [ssh, "-t", homerelay, remote(HOME_SCRIPT, "install", HOME_KEY_FILE)]}]
        if server is None:
            steps += [
                {"title": "Read the gateway's Mullvad server", "capture": True, "argv": [ssh, homerelay, "cat /etc/doxy-mv-endpoint"]},
                {"title": "Relay: forward only Mullvad packets (sudo on the relay)",
                 "argv": [ssh, "-t", relay, "{RELAY_NESTED}"]},
                {"title": "Gateway: start Mullvad inside the relay link (sudo on the gateway)", "argv": [ssh, "-t", homerelay, remote(HOME_SCRIPT, "nested")]},
                {"title": "Gateway leak checks (sudo on the gateway)", "argv": [ssh, "-t", homerelay, remote(HOME_SCRIPT, "check")], "stop_on_fail": False},
            ]
        else:
            steps += server_steps(homerelay, relay, server, ssh)
    else:
        steps += [
            {"title": "Gateway: stop its Mullvad tunnel (sudo on the gateway)", "argv": [ssh, "-t", homerelay, remote(HOME_SCRIPT, "separate")]},
            {"title": "Relay: back to its own Mullvad tunnel (sudo on the relay)",
             "argv": [ssh, "-t", relay, remote(EXITRELAY_SCRIPT, "separate")]},
        ]
    steps.append({"title": "Leak test from this PC", "pc_check": True, "argv": []})
    # the relay's nested line needs the endpoint read at run time; it is checked by RUNNER's regex, then put in here
    for s in steps:
        s["argv"] = [_relay_nested_line() if a == "{RELAY_NESTED}" else a for a in s["argv"]]
    return {"mode": mode, "relay_ip": relay_ip(relay), "steps": steps}


def _relay_nested_line(also_old: bool = False) -> str:
    packed = base64.b64encode(EXITRELAY_SCRIPT.encode()).decode()
    # {ENDPOINT} is "IP PORT", filled by RUNNER only from a strict IPv4 + port match
    extra = " {OLD_ENDPOINT}" if also_old else ""
    return f'f=$(mktemp) && echo {packed} | base64 -d > "$f" && sudo bash "$f" nested {{ENDPOINT}}{extra}; c=$?; rm -f "$f"; exit $c'


def server_steps(homerelay: str, relay: str, server: tuple[str, str, int], ssh: str = "ssh") -> list[dict]:
    """Move the gateway's Mullvad link to another server (or an entry and exit), without a gap and with an undo.

    The relay first allows the old and the new server, the gateway switches, the checks run. Passed: the relay is
    narrowed to the new server. Failed: the gateway puts the old server back, which the relay still allows."""
    pub, ip, port = server
    if not re.fullmatch(r"[A-Za-z0-9+/]{43}=", pub):
        raise ValueError("The server's key is not a WireGuard key.")
    ipaddress.IPv4Address(ip)
    if not 1 <= int(port) <= 65535:
        raise ValueError("The server's port is out of range.")
    read = [ssh, homerelay, "cat /etc/doxy-mv-endpoint"]
    return [
        {"title": "Read the gateway's Mullvad server now", "capture": True, "argv": read},
        {"title": "Gateway: set the new Mullvad server (sudo on the gateway)",
         "argv": [ssh, "-t", homerelay, remote(HOME_SCRIPT, "server", pub, ip, str(port))]},
        {"title": "Read the new server", "capture": True, "argv": read},
        {"title": "Relay: allow the new and the old server while switching (sudo on the relay)",
         "argv": [ssh, "-t", relay, _relay_nested_line(also_old=True)]},
        {"title": "Gateway: start Mullvad on the new server (sudo on the gateway)",
         "argv": [ssh, "-t", homerelay, remote(HOME_SCRIPT, "nested")]},
        {"title": "Gateway leak checks (sudo on the gateway)", "argv": [ssh, "-t", homerelay, remote(HOME_SCRIPT, "check")],
         "stop_on_fail": False},
        {"title": "Relay: allow only the new server (sudo on the relay)", "only_if": "ok",
         "argv": [ssh, "-t", relay, _relay_nested_line()]},
        {"title": "It did not work: the gateway goes back to the old server (sudo on the gateway)", "only_if": "failed",
         "argv": [ssh, "-t", homerelay, remote(HOME_SCRIPT, "undo-server")]},
    ]


def fastest_relay(logins: list[str], connect=None, timeout: float = 2.0) -> tuple[str | None, dict]:
    """HOP 2 auto pick: time a TCP connect to each relay's SSH port, all at once. Returns (fastest login, {login: ms})."""
    import socket
    import time
    from concurrent.futures import ThreadPoolExecutor

    def timed(login: str):
        host = login.split("@", 1)[-1]
        start = time.monotonic()
        try:
            if connect:
                connect(host)
            else:
                socket.create_connection((host, 22), timeout=timeout).close()
        except OSError:
            return None
        return (time.monotonic() - start) * 1000

    logins = [lg for lg in dict.fromkeys(logins) if lg and "@" in lg]
    if not logins:
        return None, {}
    with ThreadPoolExecutor(max_workers=min(8, len(logins))) as pool:
        times = dict(zip(logins, pool.map(timed, logins)))
    up = {lg: ms for lg, ms in times.items() if ms is not None}
    return (min(up, key=up.get) if up else None), times


def settings_path(cfg) -> Path:
    return Path(cfg.data_dir) / "chain.json"


def load_settings(cfg) -> dict:
    try:
        data = json.loads(settings_path(cfg).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(cfg, data: dict) -> None:
    path = settings_path(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) + "\n", encoding="utf-8")


# Who can see what, per mode. Each hop: (name, what it sees, "ok" = sees no sites | "warn" = sees sites or your IP).
CHAIN = {
    "separate": [
        ("This PC > gateway", "WireGuard on your LAN: encrypted. Only if the WireGuard tunnel is on; other Hydroxy routes may not be.", "ok"),
        ("Gateway", "your home IP, timing, size. Shadowsocks is added here.", "ok"),
        ("Relay", "SEES YOUR SITES: it opens the Shadowsocks layer before its own Mullvad tunnel. Also your home IP.", "warn"),
        ("Mullvad exit", "sites and content, but only the relay's address, not yours.", "warn"),
    ],
    "nested": [
        ("This PC > gateway", "WireGuard on your LAN: encrypted. Only if the WireGuard tunnel is on; other Hydroxy routes may not be.", "ok"),
        ("Gateway", "your home IP, timing, size, and that you use Mullvad. Not your sites.", "ok"),
        ("Relay", "your home IP, timing, size, which Mullvad server. Not your sites: Mullvad ciphertext only.", "ok"),
        ("Mullvad exit", "sites and content, but only the relay's address, not yours.", "warn"),
    ],
}
WARNINGS = {
    "separate": ["If relay is hacked or logs, your browsing is exposed. Pick Nested to close this.",
                 "Relay's DNS settings decide where your lookups go."],
    "nested": ["Nested has a kill switch: if Mullvad on the gateway or the relay drops, you have no internet (no leak).",
               "Routes in Hydroxy that go to the relay directly (not through the WireGuard tunnel) stop working in this mode."],
}
COMMON = ["If the WireGuard tunnel is off, this chain does not protect this PC at all: check the switch.",
          "HTTPS still hides page content from every hop except the site. Plain HTTP is readable at the exit."]


def chain_text(mode: str, link: str = "ss") -> list[tuple[str, str]]:
    """Lines for the window: (text, "ok" | "warn")."""
    from .linktype import words
    lines = [(words(f"{name}: {sees}", link), level) for name, sees, level in CHAIN[mode]]
    return lines + [("! " + words(w, link), "warn") for w in WARNINGS[mode] + COMMON]


def exit_label(cfg) -> str:
    """The Route exit button text: where the chain comes out, by the last mode set from this PC."""
    mode = load_settings(cfg).get("mode")
    where = {"nested": "VPN exit via the gateway (nested)", "separate": "VPN exit via the relay"}.get(
        mode, "not set: your last hop is the exit")
    return f"ROUTE EXIT : {where}"


def run_in_console(steps: dict) -> None:
    python = Path(sys.executable).with_name("python.exe")
    fd, plan_file = tempfile.mkstemp(prefix="doxy-chain-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(steps, f)
    argv = [str(python if python.exists() else sys.executable), "-I", "-c", RUNNER, plan_file]
    if sys.platform == "win32":
        subprocess.Popen(argv, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0), cwd=os.environ.get("USERPROFILE"))
        return
    for terminal, flag in (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("konsole", "-e"), ("xterm", "-e"),
                           ("qterminal", "-e"), ("alacritty", "-e"), ("kitty", "")):
        found = shutil.which(terminal)
        if found:
            subprocess.Popen([found, *([flag] if flag else []), *argv], start_new_session=True)
            return
    raise OSError("No terminal program was found.")


def open_window(app) -> None:
    import tkinter as tk
    from tkinter import filedialog, ttk
    from .ui import ACCENT, BG, BOLD, CARD, FG, HOVER, MUTED, SMALL, WARN, button, label

    from . import linktype

    cfg = app.cfg
    saved = load_settings(cfg)
    try:
        hop_data = json.loads((Path(cfg.data_dir) / "profiles.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        hop_data = None
    homerelay_default = saved.get("homerelay") or (f"{cfg.gateway_user}@{cfg.gateway_host}" if cfg.gateway_user and cfg.gateway_host else f"USER@{cfg.gateway_host}")
    relay_default = saved.get("relay") or exitpick.load_target(cfg, hop_data)

    window = tk.Toplevel(app)
    window.title("Chain mode")
    window.configure(bg=BG, padx=16, pady=14)
    window.transient(app)
    label(window, "How the gateway > relay > Mullvad chain is built", FG, BOLD, bg=BG).pack(anchor="w")
    label(window, f"Last set from this PC: {saved.get('mode', 'separate (not set from Hydroxy yet)')}", MUTED, SMALL,
          bg=BG).pack(anchor="w", pady=(2, 8))

    picked = tk.StringVar(window, value=saved.get("mode", "separate"))
    texts = {
        "separate": "Separate tunnels: relay opens the Shadowsocks layer and can see the sites,\n"
                    "then sends them into its own Mullvad tunnel.",
        "nested": "Nested: the gateway runs Mullvad itself, inside the link to the relay. Relay only carries\n"
                  "Mullvad ciphertext and cannot see the sites. DNS goes to Mullvad. Needs its own Mullvad key.",
    }
    for value in MODES:
        tk.Radiobutton(window, text=texts[value], value=value, variable=picked, bg=BG, fg=FG, justify="left",
                       selectcolor=HOVER, activebackground=BG, activeforeground=ACCENT, anchor="w").pack(fill="x", pady=2)

    label(window, "Link from the gateway to the relay", FG, BOLD, bg=BG).pack(anchor="w", pady=(8, 0))
    link = tk.StringVar(window, value=saved.get("link", "ss"))
    link_texts = {
        "ss": "Shadowsocks-2022 (default): fast, light, encrypted. Looks like random bytes to your ISP.",
        "vless": "VLESS + Reality (Xray): encrypted, and looks like a normal HTTPS visit to a big site.\n"
                 "Same port and kill switches. Xray is installed on the relay and the gateway (free, checksum checked).",
    }
    for value in linktype.LINKS:
        tk.Radiobutton(window, text=link_texts[value], value=value, variable=link, bg=BG, fg=FG, justify="left",
                       selectcolor=HOVER, activebackground=BG, activeforeground=ACCENT, anchor="w").pack(fill="x", pady=2)

    label(window, "Who can see what", FG, BOLD, bg=BG).pack(anchor="w", pady=(8, 0))
    board = tk.Frame(window, bg=CARD, padx=8, pady=6)
    board.pack(fill="x", pady=(2, 0))

    def draw(*_):
        for child in board.winfo_children():
            child.destroy()
        for text, level in chain_text(picked.get(), link.get()):
            label(board, text, WARN if level == "warn" else MUTED, SMALL, bg=CARD,
                  wraplength=560).pack(fill="x", anchor="w")
    picked.trace_add("write", draw)
    link.trace_add("write", draw)
    draw()

    fields = {}
    for key, title, value in (("homerelay", "HOP 1  gateway (SSH user@ip)", homerelay_default), ("relay", "HOP 2  Relay VPS (SSH user@ip)", relay_default),
                              ("sni", "VLESS disguise site", saved.get("sni", "www.microsoft.com"))):
        row = tk.Frame(window, bg=BG)
        row.pack(fill="x", pady=(6, 0))
        label(row, title, FG, SMALL, bg=BG, width=30).pack(side="left")
        if key == "relay":     # HOP 2: pick one of the relays used before, or type a new one
            entry = ttk.Combobox(row, width=32, values=saved.get("relays") or [value])
        else:
            entry = tk.Entry(row, width=34, bg=CARD, fg=FG, insertbackground=FG, relief="flat")
        entry.insert(0, value)
        entry.pack(side="left", padx=10, ipady=3)
        fields[key] = entry
        if key == "relay":
            picked_note = label(row, "", MUTED, SMALL, bg=BG)

            def auto_pick(box=entry, note=picked_note):
                note.configure(text="timing relays...")
                logins = [box.get().strip(), *box.cget("values")]

                def work():
                    best, times = fastest_relay(list(logins))
                    def show():
                        if best:
                            box.set(best)
                            note.configure(text=f"fastest: {times[best]:.0f} ms ({sum(t is not None for t in times.values())}/{len(times)} up)")
                        else:
                            note.configure(text="none answered: turn the WireGuard tunnel off (relays take SSH from home only)")
                    window.after(0, show)
                threading.Thread(target=work, daemon=True).start()
            button(row, "Auto pick", auto_pick).pack(side="left")
            picked_note.pack(side="left", padx=8)

    key_file = tk.StringVar(window, value="")
    row = tk.Frame(window, bg=BG)
    row.pack(fill="x", pady=(6, 0))
    label(row, "HOP 3  gateway Mullvad .conf", FG, SMALL, bg=BG, width=30).pack(side="left")
    shown = label(row, "sets your exit server (a second Mullvad device, not the relay's)", MUTED, SMALL, bg=BG)

    def browse():
        chosen = filedialog.askopenfilename(title="Mullvad WireGuard file for the gateway", parent=window,
                                            filetypes=[("WireGuard", "*.conf"), ("All", "*.*")])
        if chosen:
            key_file.set(chosen)
            shown.configure(text=Path(chosen).name)
    button(row, "Choose", browse).pack(side="left", padx=10)
    shown.pack(side="left")
    label(window, MULTIHOP_TIP, MUTED, SMALL, bg=BG, wraplength=760).pack(anchor="w", pady=(2, 0))

    # Nested only: pick the gateway's Mullvad entry and exit from Mullvad's list. The key stays on the gateway.
    servers: dict[str, mullvadlist.Server] = {}
    ONE = "none: one server"
    row = tk.Frame(window, bg=BG)
    row.pack(fill="x", pady=(6, 0))
    label(row, "Mullvad entry and exit", FG, SMALL, bg=BG, width=30).pack(side="left")
    entry_box = ttk.Combobox(row, width=40, state="readonly", values=[ONE])
    exit_box = ttk.Combobox(row, width=40, state="readonly", values=[])
    entry_box.set(ONE)
    servers_note = label(window, "Optional, Nested only. Press Load servers to choose; leave Exit empty to keep the "
                                 "gateway's server as it is.", MUTED, SMALL, bg=BG)

    def load_servers():
        servers_note.configure(text="Loading Mullvad's server list...")

        def work():
            try:
                found, error = mullvadlist.fetch(), None
            except (OSError, ValueError) as exc:
                found, error = [], exc

            def show():
                if error is not None or not found:
                    servers_note.configure(text=f"Could not load Mullvad's server list ({type(error).__name__ if error else 'empty'}).")
                    return
                servers.clear()
                servers.update({s.label(): s for s in found})
                names = list(servers)
                entry_box.configure(values=[ONE, *names])
                exit_box.configure(values=names)
                for box, key in ((entry_box, "mv_entry"), (exit_box, "mv_exit")):
                    old = next((n for n in names if n.split()[0] == saved.get(key)), None)
                    if old:
                        box.set(old)
                servers_note.configure(text=f"{len(names)} servers. Entry and exit at different hosting companies "
                                            "keep any one company from seeing both ends.")
            window.after(0, show)
        threading.Thread(target=work, daemon=True).start()
    button(row, "Load servers", load_servers).pack(side="left", padx=10)
    entry_row = tk.Frame(window, bg=BG)
    entry_row.pack(fill="x", pady=(2, 0))
    label(entry_row, "Entry", MUTED, SMALL, bg=BG, width=8).pack(side="left", padx=(220, 0))
    entry_box.pack(side="left")
    label(entry_row, "Exit", MUTED, SMALL, bg=BG, width=6).pack(side="left", padx=(10, 0))
    exit_box.pack(side="left")
    servers_note.pack(anchor="w", pady=(2, 0))

    def chosen_server():
        exit_server = servers.get(exit_box.get())
        if exit_server is None:
            return None, None, None
        entry = servers.get(entry_box.get())
        return mullvadlist.endpoint(exit_server, entry), entry, exit_server

    label(window, "Turn the WireGuard tunnel off first if your relay only accepts SSH from your home address.\n"
                  "A window opens for the sudo passwords. Your SSH logins to the gateway and the relay are not changed.",
          WARN, SMALL, bg=BG).pack(anchor="w", pady=(10, 0))
    message = label(window, "", WARN, SMALL, bg=BG)
    message.pack(anchor="w", pady=(4, 0))

    def switch():
        try:
            relay = fields["relay"].get().strip()
            new_relay = bool(saved.get("relay")) and relay != saved["relay"]
            # VLESS keys belong to one relay, so a new relay with VLESS sets the keys up again
            changed = link.get() if link.get() != saved.get("link", "ss") or (new_relay and link.get() == "vless") else None
            server, entry, exit_server = chosen_server()
            if server and picked.get() != "nested":
                raise ValueError("The Mullvad entry and exit are for Nested mode. Pick Nested, or clear the Exit.")
            steps = plan(picked.get(), fields["homerelay"].get(), relay, key_file.get() or None,
                         shutil.which("ssh") or "ssh", shutil.which("scp") or "scp",
                         link=changed, sni=fields["sni"].get(), new_relay=new_relay, server=server)
            relays = [relay] + [r for r in saved.get("relays", [saved.get("relay")]) if r and r != relay]
            save_settings(cfg, {**saved, "mode": picked.get(), "homerelay": fields["homerelay"].get().strip(),
                                "relay": relay, "relays": relays[:10], "link": link.get(),
                                "sni": linktype.check_sni(fields["sni"].get()),
                                **({"mv_entry": entry.hostname if entry else "", "mv_exit": exit_server.hostname}
                                   if server else {})})
            run_in_console(steps)
        except (OSError, ValueError) as exc:
            message.configure(text=str(exc))
            return
        window.destroy()
        app.footer.configure(text=f"Switching the chain to {picked.get()}: finish in the window that opened.")

    foot = tk.Frame(window, bg=BG)
    foot.pack(fill="x", pady=(10, 0))
    button(foot, "Switch", switch, primary=True).pack(side="right")
    button(foot, "Cancel", window.destroy).pack(side="right", padx=8)
