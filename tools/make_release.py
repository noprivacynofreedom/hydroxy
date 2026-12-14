"""Make the two downloads to share:  python tools/make_release.py

    dist/release/Hydroxy-<date>-windows.zip   and   Hydroxy-<date>-linux.tar.gz

Each holds the app, an installer and README.txt. Nothing from config.json or data/ goes in, and the result is
scanned for this PC's own addresses and names: a hit stops the release. Run the tests first.
"""
from __future__ import annotations

import hashlib
import ipaddress
import io
import json
import re
import sys
import tarfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from build import build  # noqa: E402

PACKAGING = ROOT / "packaging"
OUT = ROOT / "dist" / "release"
GENERIC = {"192.168.1.1", "127.0.0.1", "", "DIRECT", "HOME-WARP", "HOME-DIRECT", "steam.exe", "steamwebhelper.exe", "steamservice.exe", "gameoverlayui.exe"}   # app-wide words, not personal
SHARED_IPS = {"1.1.1.1", "1.0.0.1", "8.8.8.8", "8.8.4.4", "9.9.9.9"}   # public DNS: the same on every PC


def public(ip: str) -> bool:
    """An internet address saved by this PC (a relay, an exit, home). Home-network and tunnel addresses are the same on many PCs."""
    try:
        return ipaddress.ip_address(ip).is_global and ip not in SHARED_IPS
    except ValueError:
        return False


def private_words(root: Path = ROOT) -> set[str]:
    """What must not appear in a download: values from this PC's own settings, plus names in private/words.txt."""
    words: set[str] = {str(root), str(root).replace("\\", "/"), Path.home().name}

    def collect(value):
        if isinstance(value, str):
            words.add(value)
        elif isinstance(value, dict):
            for item in value.values():
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    for place in (root, root / "src"):
        config = place / "config.json"
        if config.is_file():
            collect(json.loads(config.read_text(encoding="utf-8")))
        for hop_file, key in ((place / "data" / "profiles.json", "hops"), (place / "data" / "routing.json", "servers")):
            if hop_file.is_file():
                for entry in json.loads(hop_file.read_text(encoding="utf-8")).get(key, []):
                    words.add(str(entry.get("server", "")))
        for saved in sorted((place / "data").glob("*.json")):   # every address saved by this PC (relays, home, exits)
            text = saved.read_text(encoding="utf-8", errors="ignore")
            words.update(ip for ip in re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text) if public(ip))
        extra = place / "data" / "release-private-words.txt"   # git-ignored
        if extra.is_file():
            words.update(line.strip() for line in extra.read_text(encoding="utf-8").splitlines())
    shared = ("c:" + chr(92) + "program files", "/usr/")   # standard install places are the same on every PC
    return {w for w in words if len(w) >= 3 and w not in GENERIC and not w.lower().startswith(shared)}


def leaks(name: str, data: bytes, words: set[str]) -> list[str]:
    """Looks inside zip files too (the app is one)."""
    if data[:2] == b"PK" or data[:2] == b"#!" and b"PK\x03\x04" in data[:200]:
        with zipfile.ZipFile(io.BytesIO(data)) as inner:
            return [hit for n in inner.namelist() for hit in leaks(f"{name}/{n}", inner.read(n), words)]
    low = data.lower()

    def found(word: str) -> bool:
        needle = word.lower().encode()
        if len(word) >= 5:
            return needle in low
        # a short word counts only on its own, not inside a longer one ("abc" in "xxabcxx" is not a hit)
        return re.search(rb"(?<![a-z0-9])" + re.escape(needle) + rb"(?![a-z0-9])", low) is not None
    return [f"{name}: {w}" for w in sorted(words) if found(w)]


# The TUN service's starting settings in a download: its route is Hydroxy's own core on this PC. NIC replaces it
# with your gateway's WireGuard the first time you switch NIC on.
TUN_START = {"version": 1, "route": "Hydroxy core", "servers": [{"name": "Hydroxy core", "type": "socks5",
             "server": "127.0.0.1", "port": 7897}], "direct_programs": [], "home_cidrs": [], "block_rules": []}


def files(app: bytes) -> dict[str, dict[str, bytes]]:
    def text(name: str, newline: str) -> bytes:
        body = (PACKAGING / name).read_text(encoding="utf-8")
        return body.replace("\n", newline).encode("utf-8")
    windows = {"Hydroxy.pyzw": app, "Install.cmd": text("Install.cmd", "\r\n"),
               "README.txt": text("README.txt", "\r\n")}
    service = ROOT / "tun" / "dist" / "hydroxy-tun.release.exe"     # optional: per-app rules while NIC is on
    if service.is_file():
        windows["tun/dist/hydroxy-tun.release.exe"] = service.read_bytes()   # the name tun/manage.ps1 looks for
        windows["tun/manage.ps1"] = (ROOT / "tun" / "manage.ps1").read_bytes()
        windows["tun/settings.proposal.json"] = (json.dumps(TUN_START, indent=2) + "\n").encode()
    linux = {"Hydroxy.pyzw": app, "install.sh": text("install.sh", "\n"), "README.txt": text("README.txt", "\n")}
    script = ROOT / "tools" / "pc" / "hydroxy-wg.sh"
    if script.is_file():
        linux["hydroxy-wg.sh"] = script.read_bytes()
    return {
        "windows": windows,
        "linux": linux,
    }


def main() -> int:
    stamp = time.strftime("%Y.%m.%d")
    app = build().read_bytes()
    contents = files(app)
    words = private_words()
    found = sorted({hit for group in contents.values() for n, d in group.items() for hit in leaks(n, d, words)})
    if found:
        print("NOT released. Private details found:\n  " + "\n  ".join(found))
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    made = []
    for system, group in contents.items():
        group["SHA256SUMS.txt"] = "".join(f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in group.items()).encode()
        folder = f"Hydroxy-{stamp}-{system}"
        if system == "windows":
            path = OUT / f"{folder}.zip"
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, data in group.items():
                    archive.writestr(f"{folder}/{name}", data)
        else:
            path = OUT / f"{folder}.tar.gz"
            with tarfile.open(path, "w:gz") as archive:
                for name, data in group.items():
                    info = tarfile.TarInfo(f"{folder}/{name}")   # owner stays empty: no user name in the file
                    info.size, info.mtime = len(data), int(time.time())
                    info.mode = 0o755 if name.endswith(".sh") else 0o644
                    archive.addfile(info, io.BytesIO(data))
        made.append(path)
    for path in made:
        print(f"{path}\n  SHA-256 {hashlib.sha256(path.read_bytes()).hexdigest()}")
    print(f"Scanned for {len(words)} private words: none found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
