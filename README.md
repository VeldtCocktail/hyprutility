# hyprutility

A GUI (plus CLI) to configure **Hyprland** from its Lua config — built first
for the **CachyOS + Noctalia** layout, works with any Hyprland ≥ 0.55 Lua
config on any distro.

Since Hyprland 0.55 the config language is Lua (`~/.config/hypr/hyprland.lua`,
using the `hl.*` API); the old hyprlang `.conf` syntax is deprecated.
hyprutility edits the Lua files directly — **without executing them** and
without reformatting them: it parses the statements it understands
(`hl.bind`, `hl.monitor`, `hl.config`, `hl.window_rule`, `hl.workspace_rule`,
`hl.env`, autostart `hl.exec_cmd`, variable assignments, `require` lines),
records their exact spans in the file, and only ever replaces the span you
edited. Comments, unknown Lua and your formatting survive untouched.

The GUI (v0.2) uses a unified design system: header bar, sidebar
navigation, cards, dark theme by default (light follows the OS where
detectable, toggle in the header), one accent colour, 8pt spacing.

## Layout it expects (priority target)

```
~/.config/hypr/
├── hyprland.lua            # entry, require()s the modules below
└── config/
    ├── variables.lua       # PRIMARY_MONITOR, MONITOR1.., TERMINAL, ...
    ├── monitors.lua        # hl.monitor({...})
    ├── binds.lua           # hl.bind(...)
    ├── inputs.lua          # hl.config({ input = {...} })
    ├── decorations.lua     # hl.config({ general/decoration/misc = {...} })
    ├── windowrules.lua     # hl.window_rule({...})
    ├── workspaces.lua      # hl.workspace_rule({...})
    └── environment.lua     # hl.env(...)
```

This is the [cachyos-hypr-noctalia](https://github.com/CachyOS/cachyos-hypr-noctalia)
layout. Variables are resolved across files, so `output = PRIMARY_MONITOR`,
`hl.bind(mod .. " + Return", hl.dsp.exec_cmd(TERMINAL))` etc. display with
their real values — and when you edit a monitor whose output is a variable
reference, the reference is kept, not flattened to a literal. Other layouts
(single `hyprland.lua`, differently named modules) also work: every `*.lua`
under the config dir is scanned, and new statements go to the most sensible
existing file (falling back to `hyprland.lua`). Legacy `.conf` configs are
not edited (hyprutility warns if both `hyprland.conf` and `hyprland.lua`
exist, since the `.conf` can shadow the Lua config).

## What you can edit

- **Keybinds** — searchable table; add/edit/delete with an action picker:
  launch app / run command, close/kill/float/fullscreen/maximize/pin/center,
  focus/move/swap by direction, go to / move window to workspace (incl.
  follow), focus/move to monitor, special workspace, resize, groups, submap,
  DPMS, reload, exit, mouse drag/resize, or a raw custom dispatcher. Flags
  (locked, repeating, release, mouse, non-consuming, …) and descriptions.
  Binds whose action is a Lua `function()` are shown read-only.
  Noctalia binds are just commands, e.g.
  `noctalia-shell ipc call settings toggle` (Super+Z on CachyOS).
- **Monitors** — visual layout canvas: drag rectangles to reposition (snaps
  to neighbouring edges), plus fields for output/mode/position/scale/
  transform/mirror/vrr/bitdepth/disabled. Live outputs and modes are offered
  from `hyprctl monitors all -j` when Hyprland is running, and a monitor can
  be tested live via `hyprctl eval` before saving.
- **Appearance / Input** — typed fields for `hl.config` sections
  (gaps, border, layout, rounding, opacity, blur, shadow, animations, VRR;
  kb_layout/variant/options, follow_mouse, sensitivity, repeat, touchpad…).
  Existing values are edited in place; new keys are appended as a small
  `hl.config({...})` to the matching module.
- **Window rules / Workspace rules** — add/edit/delete with common fields;
  fields hyprutility doesn't model are preserved as-is.
- **Env / Autostart** — `hl.env` variables and `hl.on("hyprland.start", …)`
  `hl.exec_cmd` commands.
- **Files** — config file list, open in editor, manual backup, restore.

## Safety

- Nothing is written until you press **Save**, which first shows a unified
  **diff** of exactly what will change.
- Saving makes a **timestamped backup** of every touched file under
  `~/.config/hypr/.hyprutility-backups/<timestamp>/` (restorable from the
  Files tab), then writes atomically (temp file + rename).
- Unknown Lua is never rewritten; only the statement you edited changes.
- After saving you're offered `hyprctl reload`, and config errors
  (`hyprctl configerrors`) are surfaced. **Check config** also flags
  duplicate binds/monitors, unbalanced brackets and odd monitor modes.
- It works without Hyprland running (pure file editing); live features
  simply disable themselves. Use `--config-dir` to edit another machine's
  config or a test copy.

## Install

Python 3.10+, standard library only (Tkinter for the GUI). No runtime
dependencies.

Tkinter per distro:

| Distro | Command |
|---|---|
| Arch / CachyOS / Manjaro | `sudo pacman -S tk` |
| Debian / Ubuntu | `sudo apt install python3-tk` |
| Fedora | `sudo dnf install python3-tkinter` |
| openSUSE | `sudo zypper install python3-tk` |
| Void | `sudo xbps-install python3-tkinter` |
| NixOS | `python3` with `tkinter` from nixpkgs (`python312Packages.tkinter`) |

Then either:

```sh
pipx install .          # from a clone of this repo
# or
pip install --user .
# or just run it in place:
python3 -m hyprutility
```

### Single-file executable

```sh
./build.sh              # tests + PyInstaller -> dist/hyprutility
./dist/hyprutility      # GUI; CLI subcommands work too
```

CI also builds and uploads the Linux binary as an artifact. Note: the
PyInstaller binary bundles Python/Tk, so it runs without the `tk` package,
but it is built for the architecture/glibc it was built on — build on (or
for) the machine you ship to.

## Usage

```sh
hyprutility                                   # GUI (~/.config/hypr)
hyprutility --config-dir /path/to/hypr        # GUI on another config
hyprutility list-binds
hyprutility list-monitors                     # config + live (hyprctl)
hyprutility check                             # problems, duplicates, hyprctl errors
hyprutility backup                            # snapshot all config .lua files
```

## Development

```sh
python3 -m unittest discover -s tests -v
```

Tests run against a realistic CachyOS-style fixture tree in
`tests/fixtures/cachy/` and cover parser round-trip preservation, bind
add/edit/delete generation, monitor edits (incl. variable references),
config edits, and backup/restore.

## Compatibility notes & sources

Syntax verified against the official Hyprland wiki (Lua config, ≥0.55):
[dispatchers](https://wiki.hypr.land/configuring/core/dispatchers/),
[bind flags](https://wiki.hypr.land/configuring/core/binds/flags/),
[monitors](https://wiki.hypr.land/configuring/core/monitors/),
[window rules](https://wiki.hypr.land/configuring/core/rules/window-rules/),
workspace rules; the [CachyOS wiki Hyprland page](https://wiki.cachyos.org/configuration/desktop_environments/hyprland/)
and the [cachyos-hypr-noctalia](https://github.com/CachyOS/cachyos-hypr-noctalia)
README for the file layout, `variables.lua` monitor assignments and
Super+Z Noctalia settings; Noctalia IPC commands
(`noctalia-shell ipc call settings toggle`, `… launcher toggle`) from the
Noctalia shell docs. CachyOS's actual module file contents were not
directly readable during development, so fixtures are modelled on the
documented layout and standard `hl.*` syntax — the parser is deliberately
tolerant of variations (extra fields, unknown statements, ordering).

Known limitations (v0.1): no editing of legacy `.conf` files; Lua-function
binds and arbitrary Lua logic are read-only; animations/curves
(`hl.curve`/`hl.animation`), devices (`hl.device`) and layer rules are
preserved but not yet editable in the GUI; submap contents are listed as
ordinary binds.

## License

MIT — see [LICENSE](LICENSE).
