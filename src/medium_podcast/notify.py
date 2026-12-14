from __future__ import annotations

import logging
import platform
import subprocess

log = logging.getLogger(__name__)


def notify(title: str, message: str, enabled: bool = True) -> None:
    log.info("%s：%s", title, message)
    if not enabled or platform.system() != "Darwin":
        return
    script = f"display notification {_q(message)} with title {_q(title)}"
    subprocess.run(["osascript", "-e", script], check=False, capture_output=True)


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"')[:200] + '"'
