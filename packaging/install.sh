#!/bin/sh
# Installs Hydroxy for the current user. No root needed.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
dest="${XDG_DATA_HOME:-$HOME/.local/share}/hydroxy"

if ! python3 -c 'import sys, tkinter; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
    echo "Python 3.12 or newer with tkinter was not found. See README.txt." >&2
    exit 1
fi
old="${XDG_DATA_HOME:-$HOME/.local/share}/doxy"     # an older Doxy install: keep its settings and data
if [ -d "$old" ] && [ ! -d "$dest" ]; then
    mkdir -p "$dest"
    [ -d "$old/data" ] && cp -a "$old/data" "$dest/"
    [ -f "$old/config.json" ] && cp -a "$old/config.json" "$dest/"
fi
mkdir -p "$dest"
chmod 700 "$dest"
cp "$here/Hydroxy.pyzw" "$dest/"
python3 "$dest/Hydroxy.pyzw" --install
echo "Hydroxy is in $dest"
echo "It also needs the mihomo core, and for NIC: wireguard-tools, nftables and resolvconf. See README.txt."

script="$here/hydroxy-wg.sh"
if [ -f "$script" ] && command -v sudo >/dev/null 2>&1 && command -v pkexec >/dev/null 2>&1; then
    echo "The tunnel script can be installed owned by root, so that only root can change it. sudo may ask for your password."
    if sudo install -d -m 755 /usr/libexec/hydroxy && sudo install -o root -g root -m 755 "$script" /usr/libexec/hydroxy/; then
        echo "The tunnel script is in /usr/libexec/hydroxy, owned by root."
    else
        echo "The tunnel script stays in your user folder, where your own user can change it."
    fi
fi
