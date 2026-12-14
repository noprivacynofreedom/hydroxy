#!/bin/sh
# Hydroxy: the full WireGuard tunnel ("Everywhere" mode) on Linux. Runs as root (Hydroxy starts it with pkexec).
#   hydroxy-wg.sh up     [GATEWAY] [LOG]   route every connection on this computer through the tunnel
#   hydroxy-wg.sh down   [GATEWAY] [LOG]   remove the tunnel and its kill switch; the computer connects normally
#   hydroxy-wg.sh status [GATEWAY] [LOG]
# GATEWAY is the gateway's address inside the tunnel (tools/homerelay/setup-wireguard.sh uses 10.10.0.1).
# The config comes from ~/hydroxy-pc.conf of the user who asked (it is moved to /etc/wireguard/hydroxy.conf, 0600).
# Failsafes:
#   - only a full tunnel is accepted: AllowedIPs 0.0.0.0/0 and a DNS line; ::/0 is added so IPv6 goes inside too.
#   - a kill switch (nftables table inet hydroxy_ks) lets traffic out only through the tunnel, the tunnel's own
#     encrypted packets, loopback and DHCP. Every other connection, DNS and IPv6 included, is rejected; unasked-for
#     inbound connections are dropped. It stays in place if the gateway stops answering (fail closed) and is
#     removed only by "down".
#   - virtual machines and containers: NAT guests (libvirt/KVM, VirtualBox NAT, Docker, LXD) are routed into the
#     tunnel or dropped (forward chain). Bridged guests are cut off from the network (table bridge hydroxy_br),
#     because a bridge would carry them around the tunnel.
#   - after switching, the internet is tested through the tunnel; if that fails, everything is undone.
# Keys are never printed or logged.
set -u
PATH=/usr/sbin:/usr/bin:/sbin:/bin
CMD=${1:-status}
GW=${2:-10.10.0.1}
LOG=${3:-/dev/null}
NAME=hydroxy
CONF=/etc/wireguard/$NAME.conf
MARK=0xca6c          # the firewall mark wg-quick gives the tunnel's own packets (51820)

case "$GW" in
  *[!0-9.]*|"") echo "bad gateway address"; exit 2 ;;
esac
case "$CMD" in up|down|status) ;; *) echo "usage: $0 up|down|status [gateway] [log]"; exit 2 ;; esac
case "$LOG" in
  /dev/null|/var/log/hydroxy/?*) ;;
  *) echo "refused: the log must be /dev/null or a file inside /var/log/hydroxy"; exit 2 ;;
esac
case "$LOG" in
  */../*|*/..) echo "refused: the log must stay inside /var/log/hydroxy"; exit 2 ;;
esac

USER_HOME=
if [ -n "${PKEXEC_UID:-}" ]; then
  USER_HOME=$(getent passwd "$PKEXEC_UID" | cut -d: -f6)
fi

log() {
  echo "$(date +%Y-%m-%dT%H:%M:%S) $*" >> "$LOG" 2>/dev/null
  echo "$*"
}
finish() {
  exit "${1:-0}"
}
check_config() {
  grep -Eq '^[[:space:]]*AllowedIPs[[:space:]]*=.*0\.0\.0\.0/0' "$1" \
    || { log "FAIL: this config is not a full tunnel (AllowedIPs has no 0.0.0.0/0). Nothing was changed."; return 1; }
  grep -Eq '^[[:space:]]*DNS[[:space:]]*=' "$1" \
    || { log "FAIL: this config has no DNS line, so lookups could go around the tunnel. Add one. Nothing was changed."; return 1; }
  ! grep -Eiq '^[[:space:]]*(preup|postup|predown|postdown)[[:space:]]*=' "$1" \
    || { log "FAIL: this config has PreUp, PostUp, PreDown or PostDown lines, which run commands as root. Remove them. Nothing was changed."; return 1; }
}

killswitch_on() {
  # $1 = the uplink interface (the one the default route used before the tunnel), $2 = endpoint "IP:PORT"
  up_if=$1; ep_ip=${2%:*}; ep_port=${2##*:}
  ep_ip=$(echo "$ep_ip" | tr -d '[]')
  case "$ep_ip" in *:*) ep_rule="ip6 saddr $ep_ip udp sport $ep_port accept" ;; *) ep_rule="ip saddr $ep_ip udp sport $ep_port accept" ;; esac
  vm_in='iifname "virbr*" accept
    iifname "docker*" accept
    iifname "br-*" accept
    iifname "vboxnet*" accept
    iifname "vmnet*" accept
    iifname "lxdbr*" accept'
  vm_out='oifname "virbr*" accept
    oifname "docker*" accept
    oifname "br-*" accept
    oifname "vboxnet*" accept
    oifname "vmnet*" accept
    oifname "lxdbr*" accept'
  bridge_rules=""
  [ -n "$up_if" ] && bridge_rules="table bridge hydroxy_br {
  chain forward {
    type filter hook forward priority 0; policy accept;
    iifname \"$up_if\" drop
    oifname \"$up_if\" drop
  }
}"
  nft -f - <<EOF
table inet hydroxy_ks
delete table inet hydroxy_ks
table bridge hydroxy_br
delete table bridge hydroxy_br
table inet hydroxy_ks {
  chain out {
    type filter hook output priority 0; policy accept;
    oifname "lo" accept
    oifname "$NAME" accept
    meta mark $MARK accept
    udp sport 68 udp dport 67 accept
    meta nfproto ipv6 icmpv6 type { nd-router-solicit, nd-neighbor-solicit, nd-neighbor-advert } accept
    $vm_out
    reject
  }
  chain in {
    type filter hook input priority 0; policy accept;
    iifname "lo" accept
    iifname "$NAME" ct state established,related accept
    $ep_rule
    udp sport 67 udp dport 68 accept
    meta nfproto ipv6 icmpv6 type { nd-router-advert, nd-neighbor-solicit, nd-neighbor-advert } accept
    $vm_in
    drop
  }
  chain fwd {
    type filter hook forward priority 0; policy accept;
    oifname "$NAME" accept
    iifname "$NAME" ct state established,related accept
    drop
  }
}
$bridge_rules
EOF
}
killswitch_off() { nft delete table inet hydroxy_ks 2>/dev/null; nft delete table bridge hydroxy_br 2>/dev/null; true; }

[ "$(id -u)" = 0 ] || { echo "run as root (pkexec)"; exit 1; }
if [ "$LOG" != /dev/null ]; then
  [ -L /var/log/hydroxy ] && { echo "refused: /var/log/hydroxy is a symbolic link"; exit 2; }
  [ -d /var/log/hydroxy ] || mkdir -m 755 /var/log/hydroxy
  [ -L "$LOG" ] && { echo "refused: $LOG is a symbolic link"; exit 2; }
  [ -e "$LOG" ] || (umask 022; : > "$LOG")
fi
log "start: cmd=$CMD"

case "$CMD" in
  up)
    for tool in wg wg-quick nft curl; do
      command -v "$tool" >/dev/null 2>&1 || { log "FAIL: $tool is not installed (install wireguard-tools, nftables and curl)."; finish 1; }
    done
    if ip link show "$NAME" >/dev/null 2>&1; then log "FAIL: the tunnel is already up. Run down first. Nothing was changed."; finish 1; fi
    if [ -n "$USER_HOME" ] && [ -f "$USER_HOME/hydroxy-pc.conf" ]; then
      ! [ -L "$USER_HOME/hydroxy-pc.conf" ] || { log "FAIL: the WireGuard config in your home folder is a link, not a file. Import it again in Hydroxy's setup. Nothing was changed."; finish 1; }
      check_config "$USER_HOME/hydroxy-pc.conf" || finish 1
      install -m 600 -o root -g root "$USER_HOME/hydroxy-pc.conf" "$CONF" && rm -f "$USER_HOME/hydroxy-pc.conf"
      log "config moved from your home folder into /etc/wireguard"
    fi
    [ -f "$CONF" ] || { log "FAIL: no WireGuard config. Import one in Hydroxy's setup."; finish 1; }
    check_config "$CONF" || finish 1
    if ! grep -Eq '^[[:space:]]*AllowedIPs[[:space:]]*=.*::/0' "$CONF"; then
      sed -i -E 's#^([[:space:]]*AllowedIPs[[:space:]]*=.*0\.0\.0\.0/0.*)$#\1, ::/0#' "$CONF"
      log "added ::/0 so IPv6 cannot go around the tunnel"
    fi
    if ! command -v resolvconf >/dev/null 2>&1 && ! command -v resolvectl >/dev/null 2>&1; then
      log "FAIL: wg-quick needs resolvconf or systemd-resolved to set the tunnel's DNS. Nothing was changed."; finish 1
    fi
    UPLINK=$(ip route show default 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "dev") {print $(i + 1); exit}}')
    if ! wg-quick up "$CONF" >/dev/null 2>&1; then
      wg-quick down "$CONF" >/dev/null 2>&1
      log "FAIL: wg-quick could not bring the tunnel up. Nothing was changed."; finish 1
    fi
    ENDPOINT=$(wg show "$NAME" endpoints 2>/dev/null | awk '{print $2; exit}')
    killswitch_on "$UPLINK" "$ENDPOINT" || { wg-quick down "$CONF" >/dev/null 2>&1; log "FAIL: could not set the kill switch. Tunnel removed."; finish 1; }
    i=0; up=no
    while [ $i -lt 25 ]; do
      ping -c 1 -W 1 "$GW" >/dev/null 2>&1
      if [ "$(wg show "$NAME" latest-handshakes 2>/dev/null | awk '{print $2}' | head -n 1)" != "0" ] \
         && [ -n "$(wg show "$NAME" latest-handshakes 2>/dev/null)" ]; then up=yes; break; fi
      i=$((i + 1)); sleep 1
    done
    code=$(curl -s -m 10 -o /dev/null -w '%{http_code}' https://www.gstatic.com/generate_204 2>/dev/null)
    if [ "$up" != yes ] || [ "$code" != 204 ]; then
      wg-quick down "$CONF" >/dev/null 2>&1; killswitch_off
      log "TUNNEL TEST FAILED (no handshake or no internet through it). Removed it; internet restored."; finish 1
    fi
    log "UP. Every connection on this computer goes through the tunnel. Kill switch on: fail CLOSED (stays blocked if the gateway stops)."
    ;;
  down)
    wg-quick down "$CONF" >/dev/null 2>&1 || ip link delete "$NAME" 2>/dev/null
    killswitch_off
    log "DOWN. Tunnel and kill switch removed. The computer connects normally again."
    ;;
  status)
    if ip link show "$NAME" >/dev/null 2>&1; then echo "tunnel: up"; else echo "tunnel: down"; fi
    if nft list table inet hydroxy_ks >/dev/null 2>&1; then echo "kill switch: on"; else echo "kill switch: off"; fi
    if ping -c 1 -W 2 "$GW" >/dev/null 2>&1; then echo "gateway answers: yes"; else echo "gateway answers: no"; fi
    ;;
esac
finish 0
