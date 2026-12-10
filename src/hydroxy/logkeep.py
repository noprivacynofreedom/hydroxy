"""Whether Hydroxy keeps its core log between sessions, and the size cap.

Off (the default): the log starts empty every time the core starts. On: it is kept and rolled over at LIMIT bytes
(one older copy, core.log.1). Either way secrets are removed before a line is written (core.redact).
The choice lives in data/logs.json, not in config.json.
"""
from __future__ import annotations

import json
from pathlib import Path

LIMIT = 10 * 1024 * 1024


def _file(data_dir) -> Path:
    return Path(data_dir) / "logs.json"


def keep(data_dir) -> bool:
    try:
        return bool(json.loads(_file(data_dir).read_text(encoding="utf-8")).get("keep", False))
    except (OSError, ValueError, AttributeError):
        return False


def set_keep(data_dir, on: bool) -> None:
    path = _file(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"keep": bool(on)}) + "\n", encoding="utf-8")


def prepare(log: Path, keep_it: bool) -> None:
    """Called as the core starts: wipe the log, or keep it under the size cap."""
    try:
        if not keep_it:
            log.write_text("", encoding="utf-8")
            Path(str(log) + ".1").unlink(missing_ok=True)
        elif log.is_file() and log.stat().st_size > LIMIT:
            log.replace(str(log) + ".1")
    except OSError:
        pass


def clear(log: Path) -> None:
    for path in (log, Path(str(log) + ".1")):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
