"""THROWAWAY experiment E2. Can the core's control pipe be limited to the accounts we choose?

Runs a temporary core as the normal user: no proxy port, no TCP controller, no internet use.
It only opens the pipe it created itself, and only stops the process it started.
"""
import ctypes
import csv
import io
import json
import os
import secrets
import subprocess
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

CORE = Path(r"C:\Program Files\Clash Verge\verge-mihomo.exe")
NO_WINDOW = 0x08000000
GENERIC_READ_WRITE, WRITE_DAC, OPEN_EXISTING = 0xC0000000, 0x00040000, 3
INVALID = ctypes.c_void_p(-1).value

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                 wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
kernel32.CreateFileW.restype = wintypes.HANDLE
for name in ("WriteFile", "ReadFile"):
    getattr(kernel32, name).argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                        ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
WORDS = {2: "not found", 5: "access denied", 231: "busy"}


def open_pipe(path, access=GENERIC_READ_WRITE):
    handle = kernel32.CreateFileW(path, access, 0, None, OPEN_EXISTING, 0, None)
    if handle in (None, INVALID):
        code = ctypes.get_last_error()
        return None, WORDS.get(code, f"error {code}")
    return handle, "opened"


def ask_version(path):
    """One request with NO password. Returns what happened, never any secret."""
    handle, outcome = open_pipe(path)
    if handle is None:
        return outcome
    try:
        request = b"GET /version HTTP/1.1\r\nHost: probe\r\nConnection: close\r\n\r\n"
        done = wintypes.DWORD()
        kernel32.WriteFile(handle, request, len(request), ctypes.byref(done), None)
        reply, buffer = b"", ctypes.create_string_buffer(4096)
        while b"}" not in reply and kernel32.ReadFile(handle, buffer, 4096, ctypes.byref(done), None) and done.value:
            reply += buffer.raw[:done.value]
        status = reply.split(b"\r\n", 1)[0].decode("ascii", "replace")
        return f"opened, answered '{status}' without a password"
    finally:
        kernel32.CloseHandle(handle)


def ports_of(pid):
    text = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, creationflags=NO_WINDOW).stdout
    rows = [line.split() for line in text.splitlines()]
    return [f"{r[0]} {r[1]}" for r in rows if r and r[-1] == str(pid) and (r[0] == "UDP" or "LISTENING" in r)]


def my_sid():
    out = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True,
                         creationflags=NO_WINDOW).stdout
    return next(csv.reader(io.StringIO(out)))[1]


def run(label, sddl):
    with tempfile.TemporaryDirectory(prefix="droxy-e2-") as folder:
        pipe = rf"\\.\pipe\droxy-test-{secrets.token_hex(8)}"
        config = Path(folder) / "config.yaml"
        config.write_text(json.dumps({"mode": "rule", "log-level": "info", "external-controller-pipe": pipe,
                                      "secret": secrets.token_hex(16), "tun": {"enable": False},
                                      "rules": ["MATCH,DIRECT"]}), encoding="utf-8")
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("CLASH_", "LISTEN_NAMEDPIPE", "SAFE_PATHS", "SKIP_SAFE"))}
        if sddl is not None:
            env["LISTEN_NAMEDPIPE_SDDL"] = sddl
        log = Path(folder) / "core.log"
        with log.open("w", encoding="utf-8") as out:
            core = subprocess.Popen([str(CORE), "-d", folder, "-f", str(config)], stdout=out, stderr=out,
                                    stdin=subprocess.DEVNULL, env=env, creationflags=NO_WINDOW)
            try:
                result = "not found"
                for _ in range(40):
                    time.sleep(0.25)
                    result = ask_version(pipe)
                    if result != "not found" or core.poll() is not None:
                        break
                print(f"{label}: normal user -> {result}")
                handle, outcome = open_pipe(pipe, WRITE_DAC)
                print(f"{label}: open to change permissions -> {outcome}")
                if handle is not None:
                    kernel32.CloseHandle(handle)
                print(f"{label}: core still running -> {core.poll() is None}")
                print(f"{label}: listening ports -> {ports_of(core.pid) if core.poll() is None else 'n/a'}")
            finally:
                core.terminate()
                core.wait(timeout=10)
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            if "pipe" in line.lower() or "level=error" in line:
                print(f"{label}: log: {line.split('msg=', 1)[-1].replace(pipe, '[test pipe]')[:160]}")


if __name__ == "__main__":
    run("A default permissions", None)
    run("B this user + system", f"D:P(A;;GWGR;;;{my_sid()})(A;;GWGR;;;SY)")
    run("C system only", "D:P(A;;GWGR;;;SY)")
    run("D invalid setting", "not-a-descriptor")
