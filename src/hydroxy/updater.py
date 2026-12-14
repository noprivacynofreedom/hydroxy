"""Check for a newer Hydroxy, only when the user presses the button.

Asks GitHub for the newest commit on the public repository's main branch and compares its date with the date this
copy was built. Sends nothing about this PC beyond the request itself. Nothing is downloaded or installed here:
a newer version opens the download page in the browser, where the user decides.
"""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timezone

REPO = "noprivacynofreedom/hydroxy"
BRANCH = "projects"
API = f"https://api.github.com/repos/{REPO}/commits/{BRANCH}"
PAGE = f"https://github.com/{REPO}"
TIP = "Asks github.com once, only when pressed, whether a newer Hydroxy exists. Downloads and installs nothing."


def built_at() -> datetime | None:
    """When this copy was packed, or None when it runs from source."""
    try:
        from .build_info import BUILT_AT
    except ImportError:
        return None
    try:
        return datetime.fromisoformat(BUILT_AT)
    except (TypeError, ValueError):
        return None


def latest(opener=urllib.request.urlopen, timeout: float = 15.0) -> tuple[datetime, str]:
    """(date, first line of the message) of the newest public commit."""
    request = urllib.request.Request(API, headers={"User-Agent": "hydroxy", "Accept": "application/vnd.github+json"})
    with opener(request, timeout=timeout) as resp:
        data = json.loads(resp.read(1_000_000))
    commit = data["commit"]
    when = datetime.fromisoformat(commit["committer"]["date"].replace("Z", "+00:00"))
    return when, str(commit.get("message", "")).splitlines()[0][:120] if commit.get("message") else ""


def verdict(newest: datetime, mine: datetime | None) -> tuple[bool, str]:
    """(newer, words for the user)."""
    day = newest.astimezone(timezone.utc).strftime("%d %b %Y")
    if mine is None:
        return False, (f"The newest version on GitHub is from {day}. This copy runs from source: "
                       "update it with git pull in its folder.")
    if newest > mine:
        return True, f"A newer Hydroxy is on GitHub (from {day})."
    return False, f"Hydroxy is up to date (newest on GitHub is from {day})."
