"""Config project model: load a Hyprland Lua config tree, edit it safely.

Edits are span replacements on the in-memory text of one file; nothing is
written until save(), which first makes a timestamped backup of every file
it is about to touch and then writes atomically (temp file + os.replace).
"""
from __future__ import annotations

import difflib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .luaparse import (LuaValue, RawLua, Statement, balanced_ok,
                       extract_variables, lua_repr, lua_str, parse_statements)

BACKUP_DIRNAME = ".hyprutility-backups"

# Preferred file (relative to config dir) for newly added statements.
PREFERRED_FILES = {
    "bind": ["config/binds.lua", "config/keybinds.lua", "binds.lua", "keybinds.lua"],
    "monitor": ["config/monitors.lua", "monitors.lua"],
    "window_rule": ["config/windowrules.lua", "config/window_rules.lua", "windowrules.lua"],
    "workspace_rule": ["config/workspaces.lua", "workspaces.lua"],
    "env": ["config/environment.lua", "config/env.lua", "environment.lua"],
    "autostart": ["config/autostart.lua", "autostart.lua"],
    "config": ["config/decorations.lua", "config/general.lua", "config/inputs.lua",
               "config/input.lua", "decorations.lua"],
}
CONFIG_SECTION_FILES = {
    "general": ["config/decorations.lua", "config/general.lua", "decorations.lua"],
    "decoration": ["config/decorations.lua", "decorations.lua"],
    "input": ["config/inputs.lua", "config/input.lua", "inputs.lua", "input.lua"],
    "misc": ["config/decorations.lua", "config/general.lua"],
    "animations": ["config/animations.lua", "config/decorations.lua"],
    "dwindle": ["config/decorations.lua", "config/general.lua"],
    "master": ["config/decorations.lua", "config/general.lua"],
    "gestures": ["config/inputs.lua", "config/input.lua"],
}

# ---------------------------------------------------------------------------
# Bind actions
# ---------------------------------------------------------------------------
# (id, label, param kind, lua template with {p} placeholder)
# Verified against wiki.hypr.land dispatchers page (see README sources).
ACTIONS: list[tuple[str, str, str, str]] = [
    ("exec", "Launch app / run command", "command", "hl.dsp.exec_cmd({p})"),
    ("exec_raw", "Run raw command (no shell)", "command", "hl.dsp.exec_raw({p})"),
    ("close", "Close window", "none", "hl.dsp.window.close()"),
    ("kill", "Kill window process", "none", "hl.dsp.window.kill()"),
    ("float", "Toggle floating", "none", "hl.dsp.window.float()"),
    ("fullscreen", "Toggle fullscreen", "none", "hl.dsp.window.fullscreen()"),
    ("maximize", "Toggle maximize", "none",
     'hl.dsp.window.fullscreen({ mode = "maximized" })'),
    ("pin", "Pin window (all workspaces)", "none", "hl.dsp.window.pin()"),
    ("center", "Center window", "none", "hl.dsp.window.center()"),
    ("pseudo", "Toggle pseudotiling", "none", "hl.dsp.window.pseudo()"),
    ("focus_dir", "Focus window in direction", "direction",
     "hl.dsp.focus({{ direction = {p} }})"),
    ("move_dir", "Move window in direction", "direction",
     "hl.dsp.window.move({{ direction = {p} }})"),
    ("swap_dir", "Swap window in direction", "direction",
     "hl.dsp.window.swap({{ direction = {p} }})"),
    ("focus_ws", "Go to workspace", "workspace",
     "hl.dsp.focus({{ workspace = {p} }})"),
    ("move_ws", "Move window to workspace", "workspace",
     "hl.dsp.window.move({{ workspace = {p} }})"),
    ("move_ws_follow", "Move window to workspace & follow", "workspace",
     "hl.dsp.window.move({{ workspace = {p}, follow = true }})"),
    ("focus_monitor", "Focus monitor", "monitor",
     "hl.dsp.focus({{ monitor = {p} }})"),
    ("move_monitor", "Move window to monitor", "monitor",
     "hl.dsp.window.move({{ monitor = {p} }})"),
    ("toggle_special", "Toggle special workspace", "text",
     "hl.dsp.workspace.toggle_special({p})"),
    ("resize", "Resize window (x y, relative)", "resize",
     "hl.dsp.window.resize({{ x = {x}, y = {y}, relative = true }})"),
    ("cycle_next", "Focus next window", "none", "hl.dsp.window.cycle_next()"),
    ("group_toggle", "Toggle window group", "none", "hl.dsp.group.toggle()"),
    ("group_next", "Next window in group", "none", "hl.dsp.group.next()"),
    ("group_prev", "Previous window in group", "none", "hl.dsp.group.prev()"),
    ("submap", "Enter submap", "text", "hl.dsp.submap({p})"),
    ("dpms_off", "Turn monitors off (DPMS)", "none",
     'hl.dsp.dpms({ action = "disable" })'),
    ("dpms_on", "Turn monitors on (DPMS)", "none",
     'hl.dsp.dpms({ action = "enable" })'),
    ("reload", "Reload Hyprland config", "none", "hl.dsp.reload_config()"),
    ("exit", "Exit Hyprland", "none", "hl.dsp.exit()"),
    ("drag", "Drag window (mouse bind)", "none", "hl.dsp.window.drag()"),
    ("resize_mouse", "Resize window (mouse bind)", "none",
     "hl.dsp.window.resize()"),
    ("custom", "Custom dispatcher (raw Lua)", "raw", "{p}"),
]
ACTION_BY_ID = {a[0]: a for a in ACTIONS}
DIRECTIONS = ["left", "right", "up", "down"]
BIND_FLAGS = ["locked", "repeating", "release", "mouse", "non_consuming",
              "transparent", "ignore_mods", "long_press", "click", "drag",
              "submap_universal", "dont_inhibit", "auto_consuming",
              "allow_input_capture"]


def _table_arg(raw: str, key: str) -> Optional[str]:
    m = re.search(r"\b" + key + r"\s*=\s*(\"(?:\\.|[^\"\\])*\"|'[^']*'|-?\d+|[A-Za-z_][\w.]*)", raw)
    return m.group(1) if m else None


def _unq(s: Optional[str]) -> str:
    if s is None:
        return ""
    if len(s) >= 2 and s[0] in "\"'":
        from .luaparse import unquote
        return unquote(s)
    return s


def classify_dispatcher(raw: str, variables: dict[str, Any]) -> tuple[str, str]:
    """Return (action_id, param) for a dispatcher expression."""
    r = raw.strip()
    m = re.match(r"hl\.dsp\.exec_cmd\(\s*(\"(?:\\.|[^\"\\])*\"|'[^']*'|[A-Za-z_][\w.]*)", r)
    if m:
        p = _unq(m.group(1))
        return "exec", str(variables.get(p, p)) if not m.group(1)[0] in "\"'" else p
    m = re.match(r"hl\.dsp\.exec_raw\(\s*(\"(?:\\.|[^\"\\])*\"|'[^']*')", r)
    if m:
        return "exec_raw", _unq(m.group(1))
    simple = {
        "hl.dsp.window.close": "close", "hl.dsp.window.kill": "kill",
        "hl.dsp.window.float": "float", "hl.dsp.window.pin": "pin",
        "hl.dsp.window.center": "center", "hl.dsp.window.pseudo": "pseudo",
        "hl.dsp.window.cycle_next": "cycle_next",
        "hl.dsp.group.toggle": "group_toggle", "hl.dsp.group.next": "group_next",
        "hl.dsp.group.prev": "group_prev", "hl.dsp.exit": "exit",
        "hl.dsp.reload_config": "reload", "hl.dsp.window.drag": "drag",
    }
    for prefix, aid in simple.items():
        if re.match(re.escape(prefix) + r"\s*\(\s*(\{\s*\})?\s*\)$", r):
            return aid, ""
    if re.match(r"hl\.dsp\.window\.fullscreen\s*\(\s*(\{\s*\})?\s*\)$", r):
        return "fullscreen", ""
    if "hl.dsp.window.fullscreen" in r and '"maximized"' in r:
        return "maximize", ""
    if re.match(r"hl\.dsp\.window\.resize\s*\(\s*\)$", r):
        return "resize_mouse", ""
    m = re.match(r"hl\.dsp\.workspace\.toggle_special\(\s*(\"[^\"]*\"|'[^']*')", r)
    if m:
        return "toggle_special", _unq(m.group(1))
    m = re.match(r"hl\.dsp\.submap\(\s*(\"[^\"]*\"|'[^']*')", r)
    if m:
        return "submap", _unq(m.group(1))
    if r.startswith("hl.dsp.dpms"):
        return ("dpms_off" if "disable" in r else "dpms_on"), ""
    if r.startswith("hl.dsp.focus"):
        for key, aid in (("direction", "focus_dir"), ("monitor", "focus_monitor"),
                         ("workspace", "focus_ws")):
            v = _table_arg(r, key)
            if v is not None:
                return aid, _resolve_param(v, variables)
    if r.startswith("hl.dsp.window.move"):
        for key, aid in (("direction", "move_dir"), ("monitor", "move_monitor"),
                         ("workspace", None)):
            v = _table_arg(r, key)
            if v is not None:
                if aid is None:
                    aid = "move_ws_follow" if re.search(r"follow\s*=\s*true", r) else "move_ws"
                return aid, _resolve_param(v, variables)
    if r.startswith("hl.dsp.window.swap"):
        v = _table_arg(r, "direction")
        if v is not None:
            return "swap_dir", _unq(v)
    if r.startswith("hl.dsp.window.resize"):
        x, y = _table_arg(r, "x"), _table_arg(r, "y")
        if x is not None and y is not None:
            return "resize", f"{x} {y}"
    return "custom", r


def _resolve_param(v: str, variables: dict[str, Any]) -> str:
    if v and v[0] in "\"'":
        return _unq(v)
    if v in variables:
        return str(variables[v])
    return v


def dispatcher_lua(action_id: str, param: str) -> str:
    _id, _label, kind, template = ACTION_BY_ID[action_id]
    if kind == "none":
        return template
    if kind == "raw":
        return param.strip()
    if kind == "resize":
        parts = param.replace(",", " ").split()
        x = parts[0] if parts else "0"
        y = parts[1] if len(parts) > 1 else "0"
        return template.format(x=int(float(x)), y=int(float(y)))
    if kind == "workspace" and re.fullmatch(r"-?\d+", param.strip()):
        p = param.strip()
    elif kind == "direction":
        p = lua_str(param.strip().lower())
    else:
        p = lua_str(param.strip())
    return template.format(p=p)


def bind_lua(keys: str, action_id: str, param: str,
             flags: dict[str, Any] | None = None, description: str = "") -> str:
    parts = [lua_str(keys), dispatcher_lua(action_id, param)]
    opts: dict[str, Any] = {}
    for k, v in (flags or {}).items():
        if v:
            opts[k] = True
    if description:
        opts["description"] = description
    if opts:
        parts.append(lua_repr(opts))
    return "hl.bind(" + ", ".join(parts) + ")"


# ---------------------------------------------------------------------------
# Documents & project
# ---------------------------------------------------------------------------

@dataclass
class Document:
    path: Path                 # absolute
    rel: str                   # relative to config dir
    original: str
    text: str
    variables: dict[str, Any] = field(default_factory=dict)
    statements: list[Statement] = field(default_factory=list)

    @property
    def dirty(self) -> bool:
        return self.text != self.original

    def reparse(self, variables: dict[str, Any]) -> None:
        self.variables = variables
        self.statements = parse_statements(self.text, variables)

    def replace_span(self, start: int, end: int, new: str,
                     variables: dict[str, Any]) -> None:
        self.text = self.text[:start] + new + self.text[end:]
        self.reparse(variables)

    def append_statement(self, code: str, variables: dict[str, Any]) -> None:
        sep = "" if self.text.endswith("\n") or not self.text else "\n"
        self.text = self.text + sep + code + "\n"
        self.reparse(variables)


@dataclass
class Bind:
    doc: Document
    stmt: Statement
    keys: str                  # resolved keyspec if possible, else raw
    keys_raw: str
    action: str
    param: str
    flags: dict[str, Any]
    description: str
    editable: bool             # False for Lua-function binds

    @property
    def action_label(self) -> str:
        return ACTION_BY_ID.get(self.action, ("", self.action))[1]


@dataclass
class Monitor:
    doc: Document
    stmt: Statement
    fields: dict[str, Any]     # resolved python values
    raw_fields: dict[str, str]

    @property
    def output(self) -> str:
        return str(self.fields.get("output", ""))


class Project:
    def __init__(self, config_dir: Path):
        self.config_dir = Path(config_dir).expanduser()
        self.documents: list[Document] = []
        self.variables: dict[str, Any] = {}
        self.load()

    # -- loading ---------------------------------------------------------
    def load(self) -> None:
        self.documents = []
        files: list[Path] = []
        if self.config_dir.is_dir():
            files = sorted(p for p in self.config_dir.rglob("*.lua")
                           if BACKUP_DIRNAME not in p.parts)
            files.sort(key=lambda p: (p.name != "hyprland.lua",
                                      str(p.relative_to(self.config_dir))))
        texts = {}
        for p in files:
            try:
                texts[p] = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
        # variables first (variables.lua wins over later redefinitions only
        # if it is loaded first by hyprland.lua's require order -- we simply
        # let the first definition win, matching CachyOS layout).
        self.variables = {}
        ordered = sorted(texts, key=lambda p: (p.name != "variables.lua",
                                               str(p)))
        for p in ordered:
            for k, v in extract_variables(texts[p]).items():
                self.variables.setdefault(k, v)
        for p in files:
            if p not in texts:
                continue
            doc = Document(p, str(p.relative_to(self.config_dir)),
                           texts[p], texts[p])
            doc.reparse(self.variables)
            self.documents.append(doc)

    def reload(self) -> None:
        self.load()

    def doc_by_rel(self, rel: str) -> Optional[Document]:
        for d in self.documents:
            if d.rel == rel:
                return d
        return None

    def target_doc(self, kind: str, section: str = "") -> Document:
        prefs = (CONFIG_SECTION_FILES.get(section) if section else None) \
            or PREFERRED_FILES.get(kind, [])
        for rel in prefs:
            d = self.doc_by_rel(rel)
            if d:
                return d
        d = self.doc_by_rel("hyprland.lua")
        if d:
            return d
        # create hyprland.lua (in memory until save)
        path = self.config_dir / "hyprland.lua"
        doc = Document(path, "hyprland.lua", "",
                       "-- Created by hyprutility\n")
        doc.reparse(self.variables)
        self.documents.append(doc)
        return doc

    # -- queries ---------------------------------------------------------
    def binds(self) -> list[Bind]:
        out = []
        for doc in self.documents:
            for st in doc.statements:
                if st.kind != "bind" or len(st.args) < 2:
                    continue
                keys_arg, disp_arg = st.args[0], st.args[1]
                keys_raw = keys_arg.raw
                keys = keys_arg.as_python()
                keys = str(keys) if keys is not None else keys_raw
                disp_raw = doc.text[st.arg_spans[1][0]:st.arg_spans[1][1]]
                editable = not disp_raw.lstrip().startswith("function")
                if editable:
                    action, param = classify_dispatcher(disp_raw, self.variables)
                else:
                    action, param = "custom", disp_raw
                flags: dict[str, Any] = {}
                desc = ""
                if len(st.args) >= 3 and st.args[2].kind == "table":
                    flags = {k: v for k, v in st.args[2].value.items()
                             if k != "description"}
                    desc = str(st.args[2].value.get("description", "") or "")
                out.append(Bind(doc, st, keys, keys_raw, action, param,
                                flags, desc, editable))
        return out

    def monitors(self) -> list[Monitor]:
        out = []
        for doc in self.documents:
            for st in doc.statements:
                if st.kind != "monitor":
                    continue
                tbl = st.table(0)
                fields, raw = {}, {}
                if tbl:
                    for e in tbl.entries:
                        if e.key:
                            fields[e.key] = e.value.as_python()
                            raw[e.key] = e.value.raw
                out.append(Monitor(doc, st, fields, raw))
        return out

    def statements_of(self, kind: str) -> list[tuple[Document, Statement]]:
        return [(d, s) for d in self.documents for s in d.statements
                if s.kind == kind]

    def config_values(self) -> dict[str, dict[str, Any]]:
        """section -> {key: value} merged across all hl.config calls.
        Nested tables flatten one level with dotted keys (blur.enabled)."""
        out: dict[str, dict[str, Any]] = {}
        for _doc, st in self.statements_of("config"):
            tbl = st.table(0)
            if not tbl:
                continue
            for sec_entry in tbl.entries:
                if not sec_entry.key or sec_entry.value.kind != "table":
                    continue
                sec = out.setdefault(sec_entry.key, {})
                for e in sec_entry.value.entries:
                    if not e.key:
                        continue
                    if e.value.kind == "table":
                        for sub in e.value.entries:
                            if sub.key:
                                sec[f"{e.key}.{sub.key}"] = sub.value.as_python()
                    else:
                        sec[e.key] = e.value.as_python()
        return out

    def env_vars(self) -> list[tuple[Document, Statement, str, str]]:
        out = []
        for doc, st in self.statements_of("env"):
            if len(st.args) >= 2:
                out.append((doc, st, str(st.args[0].as_python() or ""),
                            str(st.args[1].as_python() or "")))
        return out

    def autostart(self) -> list[tuple[Document, Statement, str]]:
        out = []
        for doc, st in self.statements_of("autostart"):
            if st.args:
                out.append((doc, st, str(st.args[0].as_python()
                                         or st.args[0].raw)))
        return out

    def rules(self, kind: str) -> list[tuple[Document, Statement, dict[str, Any]]]:
        out = []
        for doc, st in self.statements_of(kind):
            tbl = st.table(0)
            out.append((doc, st, dict(tbl.value) if tbl else {}))
        return out

    # -- edits -----------------------------------------------------------
    def _refresh_vars(self) -> None:
        self.variables = {}
        ordered = sorted(self.documents,
                         key=lambda d: (Path(d.rel).name != "variables.lua", d.rel))
        for d in ordered:
            for k, v in extract_variables(d.text).items():
                self.variables.setdefault(k, v)
        for d in self.documents:
            d.reparse(self.variables)

    def add_bind(self, keys: str, action: str, param: str,
                 flags: dict[str, Any] | None = None, description: str = "") -> None:
        doc = self.target_doc("bind")
        doc.append_statement(bind_lua(keys, action, param, flags, description),
                             self.variables)

    def edit_bind(self, bind: Bind, keys: str, action: str, param: str,
                  flags: dict[str, Any] | None = None, description: str = "") -> None:
        if not bind.editable:
            raise ValueError("This bind uses a Lua function; edit it in the file directly.")
        bind.doc.replace_span(bind.stmt.start, bind.stmt.end,
                              bind_lua(keys, action, param, flags, description),
                              self.variables)

    def delete_statement(self, doc: Document, stmt: Statement) -> None:
        start, end = stmt.start, stmt.end
        # swallow trailing newline + indentation of the line
        while end < len(doc.text) and doc.text[end] in " \t":
            end += 1
        if end < len(doc.text) and doc.text[end] == "\n":
            end += 1
        line_start = doc.text.rfind("\n", 0, start) + 1
        if doc.text[line_start:start].strip() == "":
            start = line_start
        doc.replace_span(start, end, "", self.variables)

    def monitor_lua(self, fields: dict[str, Any],
                    raw_fields: dict[str, str] | None = None) -> str:
        order = ["output", "mode", "position", "scale", "transform",
                 "mirror", "disabled", "vrr", "bitdepth", "icc"]
        items: dict[str, Any] = {}
        for k in order + [k for k in fields if k not in order]:
            if k not in fields or fields[k] in (None, ""):
                continue
            v = fields[k]
            # keep variable references (e.g. output = PRIMARY_MONITOR) when
            # the resolved value is unchanged
            raw = (raw_fields or {}).get(k, "")
            if raw and re.fullmatch(r"[A-Za-z_][\w.]*", raw) \
                    and str(self.variables.get(raw, "")) == str(v):
                items[k] = RawLua(raw)
            else:
                items[k] = v
        inner = ",\n    ".join(f"{k} = {lua_repr(v)}" for k, v in items.items())
        return "hl.monitor({\n    " + inner + ",\n})"

    def add_monitor(self, fields: dict[str, Any]) -> None:
        doc = self.target_doc("monitor")
        doc.append_statement(self.monitor_lua(fields), self.variables)

    def edit_monitor(self, mon: Monitor, fields: dict[str, Any]) -> None:
        mon.doc.replace_span(mon.stmt.start, mon.stmt.end,
                             self.monitor_lua(fields, mon.raw_fields),
                             self.variables)

    def set_config(self, section: str, key: str, value: Any) -> None:
        """key may be dotted for one level of nesting (blur.enabled)."""
        parts = key.split(".")
        # find existing value span (last definition wins, like Hyprland)
        found: Optional[tuple[Document, LuaValue]] = None
        for doc, st in self.statements_of("config"):
            tbl = st.table(0)
            if not tbl:
                continue
            sec = tbl.entry(section)
            if not sec or sec.value.kind != "table":
                continue
            cur: Optional[LuaValue] = sec.value
            ok = True
            for p in parts:
                e = cur.entry(p) if cur and cur.kind == "table" else None
                if e is None:
                    ok = False
                    break
                cur = e.value
            if ok and cur is not None:
                found = (doc, cur)
        if found:
            doc, val = found
            doc.replace_span(val.start, val.end, lua_repr(value), self.variables)
            return
        nested: Any = value
        for p in reversed(parts):
            nested = {p: nested}
        doc = self.target_doc("config", section)
        doc.append_statement(f"hl.config({{ {section} = {lua_repr(nested)} }})",
                             self.variables)

    def set_variable(self, name: str, value: Any) -> None:
        for doc, st in self.statements_of("assign"):
            if st.name == name and st.args:
                v = st.args[0]
                doc.replace_span(v.start, v.end, lua_repr(value), self.variables)
                self._refresh_vars()
                return
        doc = self.doc_by_rel("config/variables.lua") or self.target_doc("config")
        doc.append_statement(f"{name} = {lua_repr(value)}", self.variables)
        self._refresh_vars()

    def rule_lua(self, kind: str, fields: dict[str, Any]) -> str:
        return f"hl.{kind}({lua_repr(fields)})"

    def add_rule(self, kind: str, fields: dict[str, Any]) -> None:
        self.target_doc(kind).append_statement(
            self.rule_lua(kind, fields), self.variables)

    def edit_rule(self, doc: Document, stmt: Statement, kind: str,
                  fields: dict[str, Any]) -> None:
        doc.replace_span(stmt.start, stmt.end,
                         self.rule_lua(kind, fields), self.variables)

    def add_env(self, name: str, value: str) -> None:
        self.target_doc("env").append_statement(
            f"hl.env({lua_str(name)}, {lua_str(value)})", self.variables)

    def edit_env(self, doc: Document, stmt: Statement, name: str, value: str) -> None:
        doc.replace_span(stmt.start, stmt.end,
                         f"hl.env({lua_str(name)}, {lua_str(value)})",
                         self.variables)

    def add_autostart(self, command: str) -> None:
        doc = self.target_doc("autostart")
        # prefer inserting into an existing hyprland.start block in that doc
        for st in doc.statements:
            if st.kind == "on" and st.name == "hyprland.start":
                insert_at = st.end - 1  # before closing paren of hl.on(...)
                # find the `end)` -- insert before it
                m = re.search(r"\bend\s*\)\s*$", doc.text[st.start:st.end])
                if m:
                    pos = st.start + m.start()
                    doc.replace_span(pos, pos,
                                     f"    hl.exec_cmd({lua_str(command)})\n",
                                     self.variables)
                    return
        doc.append_statement(
            "hl.on(\"hyprland.start\", function()\n"
            f"    hl.exec_cmd({lua_str(command)})\nend)", self.variables)

    def edit_autostart(self, doc: Document, stmt: Statement, command: str) -> None:
        doc.replace_span(stmt.start, stmt.end,
                         f"hl.exec_cmd({lua_str(command)})", self.variables)

    # -- diff / save / backup -------------------------------------------
    def dirty_documents(self) -> list[Document]:
        return [d for d in self.documents if d.dirty]

    def diff(self) -> str:
        chunks = []
        for d in self.dirty_documents():
            chunks.extend(difflib.unified_diff(
                d.original.splitlines(keepends=True),
                d.text.splitlines(keepends=True),
                fromfile=f"a/{d.rel}", tofile=f"b/{d.rel}"))
        return "".join(chunks)

    def backup(self, docs: list[Document] | None = None) -> Optional[Path]:
        docs = docs if docs is not None else self.documents
        existing = [d for d in docs if d.path.exists()]
        if not existing:
            return None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = self.config_dir / BACKUP_DIRNAME / stamp
        n = 1
        while dest.exists():
            n += 1
            dest = self.config_dir / BACKUP_DIRNAME / f"{stamp}-{n}"
        for d in existing:
            target = dest / d.rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(d.path, target)
        return dest

    def save(self) -> tuple[list[str], Optional[Path]]:
        dirty = self.dirty_documents()
        if not dirty:
            return [], None
        backup_dir = self.backup(dirty)
        written = []
        for d in dirty:
            d.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(d.path.parent),
                                       prefix=".hyprutility-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(d.text)
                os.replace(tmp, d.path)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise
            d.original = d.text
            written.append(d.rel)
        return written, backup_dir

    def list_backups(self) -> list[Path]:
        base = self.config_dir / BACKUP_DIRNAME
        if not base.is_dir():
            return []
        return sorted((p for p in base.iterdir() if p.is_dir()),
                      key=lambda p: p.name, reverse=True)

    def restore_backup(self, backup_dir: Path) -> list[str]:
        restored = []
        for src in sorted(backup_dir.rglob("*.lua")):
            rel = src.relative_to(backup_dir)
            dest = self.config_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            restored.append(str(rel))
        self.load()
        return restored

    # -- checks ----------------------------------------------------------
    def check(self) -> list[tuple[str, str]]:
        """(level, message) problems: error|warning|info"""
        problems: list[tuple[str, str]] = []
        if not self.config_dir.is_dir():
            return [("error", f"Config directory does not exist: {self.config_dir}")]
        if (self.config_dir / "hyprland.conf").exists() and \
                (self.config_dir / "hyprland.lua").exists():
            problems.append(("warning",
                             "Both hyprland.conf and hyprland.lua exist; "
                             "Hyprland may load the .conf and ignore the Lua config."))
        if not self.documents:
            problems.append(("error", "No .lua files found in config directory."))
        for d in self.documents:
            if not balanced_ok(d.text):
                problems.append(("error", f"{d.rel}: unbalanced brackets"))
        seen_keys: dict[str, int] = {}
        for b in self.binds():
            seen_keys[b.keys] = seen_keys.get(b.keys, 0) + 1
        for keys, n in sorted(seen_keys.items()):
            if n > 1:
                problems.append(("warning", f"Keybind {keys!r} defined {n} times"))
        seen_out: dict[str, int] = {}
        for m in self.monitors():
            if m.output:
                seen_out[m.output] = seen_out.get(m.output, 0) + 1
            if m.fields.get("mode") and not re.fullmatch(
                    r"(\d+x\d+(@[\d.]+)?|preferred|highres|highrr|maxwidth)",
                    str(m.fields["mode"])):
                problems.append(("warning",
                                 f"Monitor {m.output}: unusual mode {m.fields['mode']!r}"))
            if m.fields.get("position") and not re.fullmatch(
                    r"(-?\d+x-?\d+|auto(-left|-right|-up|-down)?)",
                    str(m.fields["position"])):
                problems.append(("warning",
                                 f"Monitor {m.output}: unusual position {m.fields['position']!r}"))
        for out, n in sorted(seen_out.items()):
            if n > 1:
                problems.append(("warning", f"Monitor {out!r} configured {n} times"))
        return problems


def default_config_dir() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "hypr"
