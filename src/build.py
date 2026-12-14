"""Pack Hydroxy into one file: python build.py  ->  dist/Hydroxy.pyzw (needs Python to run)."""
import shutil
import tempfile
import time
import zipapp
from pathlib import Path

HERE = Path(__file__).resolve().parent
# in the project folder the sources live in src/, and the packed app goes to dist/ beside it
OUT = (HERE.parent if HERE.name == "src" else HERE) / "dist" / "Hydroxy.pyzw"
LAUNCHER = """import sys

if "--install" in sys.argv:
    from hydroxy.install import install
    print(install()) if sys.stdout else install()
else:
    from hydroxy.app import main
    sys.exit(main())
"""


def build(out: Path = OUT, icons: Path = HERE / "icons") -> Path:
    with tempfile.TemporaryDirectory() as stage:
        package = Path(stage) / "hydroxy"
        package.mkdir()
        for source in (HERE / "hydroxy").glob("*.py"):
            if source.name != "server.py":   # empty leftover from the old web version
                shutil.copy(source, package / source.name)
        for icon in icons.glob("hydroxy-*.ico"):
            shutil.copy(icon, package / icon.name)
        scripts = HERE.parent / "tools" / "pc"      # the WireGuard tunnel scripts travel inside the app
        for script in ("hydroxy-wg.ps1", "hydroxy-wg.sh"):
            if (scripts / script).is_file():
                shutil.copy(scripts / script, package / script)
        gateway = HERE.parent / "tools" / "homerelay" / "setup-wireguard.sh"   # for "Set it up for me" in the setup window
        if gateway.is_file():
            shutil.copy(gateway, package / gateway.name)
        (Path(stage) / "__main__.py").write_text(LAUNCHER, encoding="utf-8")
        (package / "build_info.py").write_text(f"BUILD = '{time.strftime('%d %b %H:%M')}'\n"
                                               f"BUILT_AT = '{time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime())}'\n",
                                               encoding="utf-8")
        out.parent.mkdir(parents=True, exist_ok=True)
        zipapp.create_archive(stage, out)
    return out


if __name__ == "__main__":
    print("Built", build())
