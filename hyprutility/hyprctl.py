"""Thin, optional wrapper around hyprctl.  Everything degrades gracefully
when Hyprland/hyprctl is not present (editing config files still works)."""
from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any, Optional


def available() -> bool:
    return shutil.which("hyprctl") is not None


def _run(args: list[str], timeout: float = 5.0) -> Optional[str]:
    if not available():
        return None
    try:
        proc = subprocess.run(["hyprctl", *args], capture_output=True,
                              text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def version() -> Optional[str]:
    out = _run(["version"])
    return out.strip().splitlines()[0] if out else None


def monitors() -> list[dict[str, Any]]:
    """Live monitors from `hyprctl monitors all -j` ([] if unavailable)."""
    out = _run(["monitors", "all", "-j"]) or _run(["monitors", "-j"])
    if not out:
        return []
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def config_errors() -> Optional[str]:
    out = _run(["configerrors"])
    return out.strip() if out is not None else None


def reload_config() -> bool:
    return _run(["reload"]) is not None


def eval_lua(code: str) -> Optional[str]:
    """Run a Lua snippet in the running compositor (hyprctl eval).
    Used for the 'test monitor live' button; syntax per Hyprland >= 0.55."""
    return _run(["eval", code])
