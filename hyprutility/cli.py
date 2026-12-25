"""Command line interface.  No arguments = GUI."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, hyprctl
from .model import Project, default_config_dir


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hyprutility",
        description="Configure Hyprland (Lua config) from a GUI or the CLI. "
                    "Built for the CachyOS + Noctalia layout "
                    "(~/.config/hypr/hyprland.lua + config/*.lua).")
    p.add_argument("--version", action="version",
                   version=f"hyprutility {__version__}")
    p.add_argument("--config-dir", type=Path, default=None,
                   help="Hyprland config directory "
                        "(default: $XDG_CONFIG_HOME/hypr or ~/.config/hypr)")
    sub = p.add_subparsers(dest="command")
    for name, helptext in [
            ("gui", "open the GUI (default)"),
            ("list-binds", "list keybinds found in the config"),
            ("list-monitors", "list monitors from config (and live, if Hyprland runs)"),
            ("check", "check the config for problems"),
            ("backup", "back up all config .lua files now")]:
        sp = sub.add_parser(name, help=helptext)
        sp.add_argument("--config-dir", type=Path,
                        default=argparse.SUPPRESS,
                        help="Hyprland config directory")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config_dir = args.config_dir or default_config_dir()
    command = args.command or "gui"

    if command == "gui":
        from .gui import run_gui
        return run_gui(config_dir)

    project = Project(config_dir)

    if command == "list-binds":
        binds = project.binds()
        if not binds:
            print("No keybinds found.")
        for b in binds:
            desc = f"  -- {b.description}" if b.description else ""
            param = f" {b.param}" if b.param else ""
            print(f"{b.keys:<32} {b.action_label}{param}{desc}   [{b.doc.rel}]")
        return 0

    if command == "list-monitors":
        mons = project.monitors()
        print("Configured monitors:")
        if not mons:
            print("  (none)")
        for m in mons:
            f = m.fields
            print(f"  {m.output or '(fallback)'}: mode={f.get('mode', 'preferred')} "
                  f"position={f.get('position', 'auto')} scale={f.get('scale', 'auto')}"
                  + (" DISABLED" if f.get("disabled") else "")
                  + f"   [{m.doc.rel}]")
        live = hyprctl.monitors()
        if live:
            print("Live monitors (hyprctl):")
            for m in live:
                modes = ", ".join(m.get("availableModes", [])[:6])
                print(f"  {m.get('name')}: {m.get('width')}x{m.get('height')}"
                      f"@{m.get('refreshRate')} at {m.get('x')}x{m.get('y')} "
                      f"scale={m.get('scale')}  modes: {modes}")
        else:
            print("Live monitors: hyprctl not available / Hyprland not running.")
        return 0

    if command == "check":
        problems = project.check()
        ver = hyprctl.version()
        print(f"Config dir: {config_dir}")
        print(f"Files: {len(project.documents)} .lua, "
              f"{len(project.binds())} binds, {len(project.monitors())} monitors")
        print(f"hyprctl: {ver or 'not available'}")
        if ver:
            errs = hyprctl.config_errors()
            if errs:
                problems.append(("error", f"hyprctl configerrors: {errs}"))
        if not problems:
            print("No problems found.")
            return 0
        for level, msg in problems:
            print(f"{level.upper()}: {msg}")
        return 1 if any(l == "error" for l, _ in problems) else 0

    if command == "backup":
        dest = project.backup()
        if dest is None:
            print("Nothing to back up (no config files found).", file=sys.stderr)
            return 1
        print(f"Backup written to {dest}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
