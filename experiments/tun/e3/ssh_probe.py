"""THROWAWAY experiment E3. Can the core reach the Pi over its own SSH link, safely and fast enough?

Runs temporary cores as the normal user. The existing tunnel is only used for comparison and is not touched.
The key file is never opened by this script; the core reads it. Nothing secret or any public IP is printed.

    python -B ssh_probe.py --selftest      no Pi, no network: checks the test itself
    python -B ssh_probe.py                 the real test (needs the test key from README.md)
"""
import argparse
import base64
import json
import os
import random
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CORE = Path(r"C:\Program Files\Clash Verge\verge-mihomo.exe")
PI, USER = "192.168.1.69", "swr"
NO_WINDOW = 0x08000000
ROUTES = {"PI-DIRECT": (1080, "off"), "PI-WARP": (1082, "on")}  # name: (today's port, expected warp)
TIMING = ("www.gstatic.com", "/generate_204")


class Relay:
    """A loopback pass-through to the Pi's SSH port, so the test can drop its own link on purpose."""

    def __init__(self, target):
        self.target, self.links = target, []
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                inside, _ = self.server.accept()
                outside = socket.create_connection(self.target, timeout=10)
            except OSError:
                if self.server.fileno() < 0:
                    return
                continue
            outside.settimeout(None)
            self.links += [inside, outside]
            for a, b in ((inside, outside), (outside, inside)):
                threading.Thread(target=self._pump, args=(a, b), daemon=True).start()

    @staticmethod
    def _pump(source, sink):
        try:
            while data := source.recv(65536):
                sink.sendall(data)
        except OSError:
            pass
        for end in (source, sink):
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def drop(self):
        links, self.links = self.links, []
        for link in links:
            try:
                link.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            link.close()

    def close(self):
        self.server.close()
        self.drop()


def free_port():
    """Free for TCP AND UDP: the core's port opens both, and Windows blocks some ports for UDP only."""
    for _ in range(200):
        # random picks: Windows hands out ports in order, and blocked ones come in whole blocks
        port = random.randrange(20000, 45000)
        with socket.socket() as tcp, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            try:
                tcp.bind(("127.0.0.1", port))
                udp.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise OSError("no port free for both TCP and UDP")


def build(route, mixed, ssh_server, ssh_port, key_path, host_key):
    if not host_key.strip():
        raise ValueError("a host key is required: with none, the core accepts ANY server")
    ssh = {"name": "PI-DIRECT", "type": "ssh", "server": ssh_server, "port": ssh_port, "username": USER,
           "private-key": str(key_path), "host-key": [host_key],
           "host-key-algorithms": [host_key.split()[0]]}
    warp = {"name": "PI-WARP", "type": "socks5", "server": "127.0.0.1", "port": 1081, "udp": False,
            "dialer-proxy": "PI-DIRECT"}  # 127.0.0.1 here means the Pi, as seen through the SSH link
    return {"mixed-port": mixed, "bind-address": "127.0.0.1", "allow-lan": False, "mode": "rule",
            "log-level": "warning", "tun": {"enable": False}, "profile": {"store-selected": False},
            "proxies": [ssh, warp], "rules": [f"MATCH,{route}"]}


def core_env(key_path):
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("CLASH_", "SAFE_PATHS", "SKIP_SAFE", "LISTEN_NAMEDPIPE"))}
    env["SAFE_PATHS"] = str(Path(key_path).parent)  # the core only reads key files from allowed folders
    return env


class Core:
    def __init__(self, folder, config, key_path):
        self.file = Path(folder) / f"config-{config['mixed-port']}.yaml"
        self.file.write_text(json.dumps(config), encoding="utf-8")
        self.port = config["mixed-port"]
        self.log = Path(folder) / f"core-{self.port}.log"
        self.args = [str(CORE), "-d", str(folder), "-f", str(self.file)]
        self.env = core_env(key_path)

    def test(self):
        done = subprocess.run([*self.args, "-t"], capture_output=True, text=True, env=self.env,
                              timeout=60, creationflags=NO_WINDOW)
        return done.returncode == 0

    def __enter__(self):
        self.out = self.log.open("w", encoding="utf-8")
        self.proc = subprocess.Popen(self.args, stdout=self.out, stderr=self.out, stdin=subprocess.DEVNULL,
                                     env=self.env, creationflags=NO_WINDOW)
        for _ in range(40):
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.5).close()
                return self
            except OSError:
                time.sleep(0.25)
        self.__exit__()
        tail = self.log.read_text(encoding="utf-8", errors="replace")[-800:]
        raise OSError(f"the test core did not start listening. Its log ends:\n{tail}")

    def __exit__(self, *_):
        self.proc.terminate()
        self.proc.wait(timeout=10)
        self.out.close()


def tunnel(port, host, target_port=80, timeout=10):
    """A SOCKS5 connection through a loopback port."""
    link = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    try:
        link.sendall(b"\x05\x01\x00")
        if link.recv(2) != b"\x05\x00":
            raise OSError("SOCKS5 greeting refused")
        name = host.encode("ascii")
        link.sendall(b"\x05\x01\x00\x03" + bytes([len(name)]) + name + target_port.to_bytes(2, "big"))
        reply = link.recv(10)
        if len(reply) < 2 or reply[1] != 0:
            raise OSError("SOCKS5 connect refused")
        return link
    except OSError:
        link.close()
        raise


def get(link, host, path, keep):
    link.sendall(f"GET {path} HTTP/1.1\r\nHost: {host}\r\n"
                 f"Connection: {'keep-alive' if keep else 'close'}\r\n\r\n".encode("ascii"))
    data = b""
    while b"\r\n\r\n" not in data or (not keep):
        chunk = link.recv(4096)
        if not chunk:
            break
        data += chunk
    return data


def works(port):
    try:
        with tunnel(port, TIMING[0]) as link:
            return b" 204 " in get(link, *TIMING, keep=False)[:64]
    except OSError:
        return False


def warp(port):
    try:
        with tunnel(port, "www.cloudflare.com") as link:
            body = get(link, "www.cloudflare.com", "/cdn-cgi/trace", keep=False)
    except OSError:
        return "failed"
    for line in body.splitlines():
        if line.startswith(b"warp="):
            return line[5:].decode("ascii", "replace")
    return "failed"


def medians(port):
    """(new connection, request on a kept connection), median milliseconds of ten."""
    fresh, kept = [], []
    for _ in range(10):
        start = time.perf_counter()
        if not works(port):
            return None
        fresh.append((time.perf_counter() - start) * 1000)
    try:
        with tunnel(port, TIMING[0]) as link:
            get(link, *TIMING, keep=True)
            for _ in range(10):
                start = time.perf_counter()
                if b" 204 " not in get(link, *TIMING, keep=True)[:64]:
                    return None
                kept.append((time.perf_counter() - start) * 1000)
    except OSError:
        return None
    return statistics.median(fresh), statistics.median(kept)


def pinned_key():
    """The Pi's host key this PC already trusts (public information)."""
    done = subprocess.run(["ssh-keygen", "-F", PI], capture_output=True, text=True, creationflags=NO_WINDOW)
    for line in done.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1] == "ssh-ed25519":
            return f"{parts[1]} {parts[2]}"
    raise SystemExit("No ed25519 host key for the Pi in known_hosts. Pass --host-key.")


def wrong_key():
    raw = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + os.urandom(32)
    return "ssh-ed25519 " + base64.b64encode(raw).decode("ascii")


def selftest():
    with tempfile.TemporaryDirectory(prefix="droxy-e3-") as folder:
        key = Path(folder) / "throwaway"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True,
                       creationflags=NO_WINDOW)
        for route in ROUTES:
            config = build(route, free_port(), "127.0.0.1", free_port(), key, wrong_key())
            print(f"core accepts the {route} test config: {Core(folder, config, key).test()}")
        try:
            build("PI-DIRECT", free_port(), PI, 22, key, " ")
            print("empty host key refused: False")
        except ValueError:
            print("empty host key refused: True")
    echo = socket.create_server(("127.0.0.1", 0))
    relay = Relay(echo.getsockname())
    client = socket.create_connection(("127.0.0.1", relay.port), timeout=3)
    far, _ = echo.accept()
    client.sendall(b"ping")
    print(f"relay passes data: {far.recv(4) == b'ping'}")
    relay.drop()
    far.settimeout(3)
    print(f"relay drop cuts the link: {far.recv(4) == b''}")
    relay.close()
    for item in (client, far, echo):
        item.close()


def real(key, host_key):
    if not Path(key).is_file():
        raise SystemExit("The test key is not there. Follow README.md first.")
    relay = Relay((PI, 22))
    try:
        with tempfile.TemporaryDirectory(prefix="droxy-e3-") as folder:
            for route, (today, expected) in ROUTES.items():
                print(f"--- {route}")
                with Core(folder, build(route, free_port(), PI, 22, key, host_key), key) as core:
                    print(f"warp: {warp(core.port)} (expected {expected})")
                    mine, usual = medians(core.port), medians(today)
                    for label, row in (("core's own SSH", mine), ("today's tunnel", usual)):
                        print(f"{label}: " + (f"new connection {row[0]:.0f} ms, kept request {row[1]:.0f} ms"
                                              if row else "measurement failed"))
                    with ThreadPoolExecutor(20) as pool:
                        print(f"20 parallel requests succeeded: {sum(pool.map(works, [core.port] * 20))}/20")
                config = build(route, free_port(), "127.0.0.1", relay.port, key, host_key)
                with Core(folder, config, key) as core:
                    before = works(core.port)
                    relay.drop()
                    start, back = time.monotonic(), None
                    while time.monotonic() - start < 30 and back is None:
                        if works(core.port):
                            back = time.monotonic() - start
                        else:
                            time.sleep(0.5)
                    print(f"worked before drop: {before}; back after drop: "
                          + (f"{back:.1f} s" if back is not None else "not within 30 s"))
            # LAST on purpose: after failed handshakes the Pi turns away new SSH links from this PC for a while.
            print("--- wrong host key (run last)")
            config = build("PI-DIRECT", free_port(), PI, 22, key, wrong_key())
            with Core(folder, config, key) as core:
                print(f"wrong host key: {sum(works(core.port) for _ in range(3))}/3 succeeded (must be 0)")
    finally:
        relay.close()


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    args = argparse.ArgumentParser()
    args.add_argument("--selftest", action="store_true")
    args.add_argument("--key", default=str(Path.home() / ".ssh" / "droxy_test"))
    args.add_argument("--host-key", default="")
    options = args.parse_args()
    if options.selftest:
        selftest()
    else:
        real(options.key, options.host_key or pinned_key())
