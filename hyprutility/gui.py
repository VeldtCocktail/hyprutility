"""Tkinter GUI (stdlib only).  Tabs: Keybinds, Monitors, Appearance,
Input, Window Rules, Workspaces, Environment/Autostart, Files.

Nothing is written to disk until Save, which shows a unified diff first;
saving makes a timestamped backup of every touched file.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Optional

try:
    import tkinter as tk
    from tkinter import messagebox, ttk
except ImportError:  # pragma: no cover
    tk = None  # type: ignore

from . import __version__, hyprctl
from .model import (ACTIONS, ACTION_BY_ID, BIND_FLAGS, DIRECTIONS, Bind,
                    Monitor, Project)

# (section, key, label, type)  type: int|float|bool|str|choice:a,b,c
APPEARANCE_FIELDS = [
    ("general", "gaps_in", "Gaps between windows (gaps_in)", "int"),
    ("general", "gaps_out", "Gaps to screen edge (gaps_out)", "int"),
    ("general", "border_size", "Border size", "int"),
    ("general", "layout", "Layout", "choice:dwindle,master,scrolling,monocle"),
    ("general", "resize_on_border", "Resize by dragging borders", "bool"),
    ("general", "allow_tearing", "Allow tearing", "bool"),
    ("decoration", "rounding", "Corner rounding", "int"),
    ("decoration", "active_opacity", "Active window opacity", "float"),
    ("decoration", "inactive_opacity", "Inactive window opacity", "float"),
    ("decoration", "dim_inactive", "Dim inactive windows", "bool"),
    ("decoration", "blur.enabled", "Blur enabled", "bool"),
    ("decoration", "blur.size", "Blur size", "int"),
    ("decoration", "blur.passes", "Blur passes", "int"),
    ("decoration", "shadow.enabled", "Shadow enabled", "bool"),
    ("decoration", "shadow.range", "Shadow range", "int"),
    ("animations", "enabled", "Animations enabled", "bool"),
    ("misc", "disable_hyprland_logo", "Disable Hyprland logo", "bool"),
    ("misc", "vrr", "VRR (0 off, 1 on, 2 fullscreen only)", "int"),
    ("dwindle", "preserve_split", "Dwindle: preserve split", "bool"),
    ("dwindle", "smart_split", "Dwindle: smart split", "bool"),
]
INPUT_FIELDS = [
    ("input", "kb_layout", "Keyboard layout (e.g. fr, us)", "str"),
    ("input", "kb_variant", "Keyboard variant", "str"),
    ("input", "kb_options", "Keyboard options", "str"),
    ("input", "follow_mouse", "Follow mouse (0/1/2/3)", "int"),
    ("input", "sensitivity", "Mouse sensitivity (-1..1)", "float"),
    ("input", "accel_profile", "Accel profile", "choice:,flat,adaptive"),
    ("input", "repeat_rate", "Key repeat rate", "int"),
    ("input", "repeat_delay", "Key repeat delay (ms)", "int"),
    ("input", "numlock_by_default", "Numlock by default", "bool"),
    ("input", "left_handed", "Left-handed mouse", "bool"),
    ("input", "touchpad.natural_scroll", "Touchpad natural scroll", "bool"),
    ("input", "touchpad.tap_to_click", "Touchpad tap to click", "bool"),
    ("input", "touchpad.disable_while_typing", "Touchpad disable while typing", "bool"),
    ("gestures", "workspace_swipe", "Workspace swipe gesture", "bool"),
]
MONITOR_FIELDS = ["output", "mode", "position", "scale", "transform",
                  "mirror", "vrr", "bitdepth", "disabled"]


def _coerce(text: str, typ: str) -> Any:
    text = text.strip()
    if typ == "int":
        return int(float(text))
    if typ == "float":
        return float(text)
    if typ == "bool":
        return text.lower() in ("true", "1", "yes", "on")
    return text


class App:
    def __init__(self, root: "tk.Tk", config_dir: Path):
        self.root = root
        self.project = Project(config_dir)
        root.title(f"hyprutility {__version__} — {config_dir}")
        root.geometry("980x640")
        self.status = tk.StringVar()
        self._build_toolbar()
        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True)
        self.bind_tab = self._tab("Keybinds")
        self.mon_tab = self._tab("Monitors")
        self.app_tab = self._tab("Appearance")
        self.inp_tab = self._tab("Input")
        self.wr_tab = self._tab("Window Rules")
        self.ws_tab = self._tab("Workspaces")
        self.env_tab = self._tab("Env / Autostart")
        self.files_tab = self._tab("Files")
        ttk.Label(root, textvariable=self.status, anchor="w").pack(fill="x")
        self.refresh_all()
        self._set_status()

    # -- scaffolding -----------------------------------------------------
    def _tab(self, title: str) -> ttk.Frame:
        frame = ttk.Frame(self.nb, padding=8)
        self.nb.add(frame, text=title)
        return frame

    def _build_toolbar(self) -> None:
        bar = ttk.Frame(self.root, padding=6)
        bar.pack(fill="x")
        ttk.Button(bar, text="Save…", command=self.save).pack(side="left")
        ttk.Button(bar, text="Discard changes", command=self.discard).pack(side="left", padx=4)
        ttk.Button(bar, text="Reload from disk", command=self.discard).pack(side="left")
        ttk.Button(bar, text="Check config", command=self.check).pack(side="left", padx=4)
        ttk.Button(bar, text="hyprctl reload", command=self.hypr_reload).pack(side="left")
        ttk.Label(bar, text=f"  Config: {self.project.config_dir}").pack(side="left")

    def _set_status(self, extra: str = "") -> None:
        dirty = self.project.dirty_documents()
        ver = hyprctl.version()
        msg = (f"{len(self.project.documents)} files, "
               f"{len(self.project.binds())} binds, "
               f"{len(self.project.monitors())} monitors · "
               + (f"unsaved changes in {len(dirty)} file(s)" if dirty
                  else "no unsaved changes")
               + f" · hyprctl: {ver or 'not available'}")
        self.status.set(msg + (f" · {extra}" if extra else ""))

    def refresh_all(self) -> None:
        self._build_binds()
        self._build_monitors()
        self._build_config_tab(self.app_tab, APPEARANCE_FIELDS)
        self._build_config_tab(self.inp_tab, INPUT_FIELDS)
        self._build_rules(self.wr_tab, "window_rule")
        self._build_rules(self.ws_tab, "workspace_rule")
        self._build_env()
        self._build_files()
        self._set_status()

    @staticmethod
    def _clear(frame: ttk.Frame) -> None:
        for child in frame.winfo_children():
            child.destroy()

    def _tree(self, frame, columns, widths) -> ttk.Treeview:
        tree = ttk.Treeview(frame, columns=columns, show="headings")
        for col, w in zip(columns, widths):
            tree.heading(col, text=col)
            tree.column(col, width=w, anchor="w")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        return tree

    # -- keybinds ---------------------------------------------------------
    def _build_binds(self) -> None:
        frame = self.bind_tab
        self._clear(frame)
        top = ttk.Frame(frame); top.pack(fill="x")
        ttk.Label(top, text="Search:").pack(side="left")
        self.bind_search = tk.StringVar()
        entry = ttk.Entry(top, textvariable=self.bind_search, width=32)
        entry.pack(side="left", padx=4)
        entry.bind("<KeyRelease>", lambda _e: self._fill_binds())
        for label, cmd in [("Add…", lambda: self._bind_dialog(None)),
                           ("Edit…", self._edit_selected_bind),
                           ("Delete", self._delete_selected_bind)]:
            ttk.Button(top, text=label, command=cmd).pack(side="left", padx=2)
        self.bind_tree = self._tree(
            frame, ["Keys", "Action", "Parameter", "Description", "File"],
            [180, 210, 300, 200, 160])
        self.bind_tree.bind("<Double-1>", lambda _e: self._edit_selected_bind())
        self._fill_binds()

    def _fill_binds(self) -> None:
        query = self.bind_search.get().lower()
        self._bind_rows: list[Bind] = []
        self.bind_tree.delete(*self.bind_tree.get_children())
        for b in self.project.binds():
            hay = f"{b.keys} {b.action_label} {b.param} {b.description}".lower()
            if query and query not in hay:
                continue
            param = b.param if b.editable else "(Lua function — read-only)"
            self.bind_tree.insert("", "end", values=(
                b.keys, b.action_label, param, b.description, b.doc.rel))
            self._bind_rows.append(b)

    def _selected_bind(self) -> Optional[Bind]:
        sel = self.bind_tree.selection()
        if not sel:
            return None
        return self._bind_rows[self.bind_tree.index(sel[0])]

    def _edit_selected_bind(self) -> None:
        b = self._selected_bind()
        if b is None:
            return
        if not b.editable:
            messagebox.showinfo("hyprutility",
                                "This bind runs a Lua function. It is shown "
                                "read-only; edit it directly in " + b.doc.rel)
            return
        self._bind_dialog(b)

    def _delete_selected_bind(self) -> None:
        b = self._selected_bind()
        if b and messagebox.askyesno("Delete bind", f"Delete {b.keys}?"):
            self.project.delete_statement(b.doc, b.stmt)
            self.refresh_all()

    def _bind_dialog(self, bind: Optional[Bind]) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("Edit keybind" if bind else "Add keybind")
        dlg.transient(self.root); dlg.grab_set()
        keys = tk.StringVar(value=bind.keys if bind else "SUPER + ")
        action = tk.StringVar(value=bind.action_label if bind else ACTIONS[0][1])
        param = tk.StringVar(value=bind.param if bind else "")
        desc = tk.StringVar(value=bind.description if bind else "")
        flag_vars = {f: tk.BooleanVar(value=bool(bind.flags.get(f)) if bind else False)
                     for f in BIND_FLAGS}
        row = 0
        def add(label, widget):
            nonlocal row
            ttk.Label(dlg, text=label).grid(row=row, column=0, sticky="w", padx=6, pady=3)
            widget.grid(row=row, column=1, sticky="ew", padx=6, pady=3)
            row += 1
        add("Keys (e.g. SUPER + SHIFT + Q)", ttk.Entry(dlg, textvariable=keys, width=46))
        combo = ttk.Combobox(dlg, textvariable=action, state="readonly",
                             values=[a[1] for a in ACTIONS], width=44)
        add("Action", combo)
        param_entry = ttk.Entry(dlg, textvariable=param, width=46)
        add("App / command / parameter", param_entry)
        hint = ttk.Label(dlg, text="")
        add("", hint)
        add("Description", ttk.Entry(dlg, textvariable=desc, width=46))
        flags_frame = ttk.LabelFrame(dlg, text="Flags")
        flags_frame.grid(row=row, column=0, columnspan=2, sticky="ew", padx=6, pady=4)
        row += 1
        for i, f in enumerate(BIND_FLAGS):
            ttk.Checkbutton(flags_frame, text=f, variable=flag_vars[f]).grid(
                row=i // 4, column=i % 4, sticky="w", padx=4)
        hints = {"command": "e.g. kitty, dolphin, noctalia-shell ipc call settings toggle",
                 "direction": "left / right / up / down",
                 "workspace": "workspace number or name (special:magic works too)",
                 "monitor": "monitor name, e.g. DP-1",
                 "resize": "x y in pixels, e.g. 40 0",
                 "text": "name", "raw": "raw hl.dsp.… Lua", "none": "(no parameter)"}
        def sync_hint(*_a):
            aid = next(a[0] for a in ACTIONS if a[1] == action.get())
            kind = ACTION_BY_ID[aid][2]
            hint.configure(text=hints.get(kind, ""))
            param_entry.configure(state="disabled" if kind == "none" else "normal")
            if kind == "direction" and param.get() not in DIRECTIONS:
                param.set("left")
        combo.bind("<<ComboboxSelected>>", sync_hint)
        sync_hint()
        def ok():
            aid = next(a[0] for a in ACTIONS if a[1] == action.get())
            flags = {f: v.get() for f, v in flag_vars.items() if v.get()}
            try:
                if bind:
                    self.project.edit_bind(bind, keys.get().strip(), aid,
                                           param.get(), flags, desc.get())
                else:
                    self.project.add_bind(keys.get().strip(), aid,
                                          param.get(), flags, desc.get())
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror("hyprutility", str(exc), parent=dlg)
                return
            dlg.destroy()
            self.refresh_all()
        btns = ttk.Frame(dlg); btns.grid(row=row, column=0, columnspan=2, pady=6)
        ttk.Button(btns, text="OK", command=ok).pack(side="left", padx=4)
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="left")

    # -- monitors ---------------------------------------------------------
    def _build_monitors(self) -> None:
        frame = self.mon_tab
        self._clear(frame)
        self.mon_canvas = tk.Canvas(frame, height=240, bg="#222222",
                                    highlightthickness=1)
        self.mon_canvas.pack(fill="x")
        self.mon_tree = self._tree(
            frame, ["Output", "Mode", "Position", "Scale", "Transform", "File"],
            [150, 160, 120, 70, 90, 180])
        self.mon_tree.bind("<<TreeviewSelect>>", lambda _e: self._draw_monitors())
        self.mon_tree.bind("<Double-1>", lambda _e: self._edit_selected_monitor())
        btns = ttk.Frame(frame); btns.pack(fill="x", pady=4)
        for label, cmd in [("Add…", lambda: self._monitor_dialog(None)),
                           ("Edit…", self._edit_selected_monitor),
                           ("Delete", self._delete_selected_monitor),
                           ("Test selected live (hyprctl eval)", self._test_monitor_live)]:
            ttk.Button(btns, text=label, command=cmd).pack(side="left", padx=2)
        ttk.Label(frame, text="Drag a rectangle to reposition (snaps to "
                              "neighbouring edges). Double-click to edit fields.").pack(anchor="w")
        self._mon_rows = self.project.monitors()
        for m in self._mon_rows:
            f = m.fields
            self.mon_tree.insert("", "end", values=(
                m.output or "(fallback)", f.get("mode", ""), f.get("position", ""),
                f.get("scale", ""), f.get("transform", ""), m.doc.rel))
        self._drag: Optional[dict[str, Any]] = None
        self.mon_canvas.bind("<Button-1>", self._mon_press)
        self.mon_canvas.bind("<B1-Motion>", self._mon_drag)
        self.mon_canvas.bind("<ButtonRelease-1>", self._mon_release)
        self.root.after(50, self._draw_monitors)

    @staticmethod
    def _mon_size(m: Monitor) -> tuple[float, float]:
        mode = str(m.fields.get("mode", ""))
        mm = re.match(r"(\d+)x(\d+)", mode)
        w, h = (float(mm.group(1)), float(mm.group(2))) if mm else (1920.0, 1080.0)
        try:
            scale = float(m.fields.get("scale", 1) or 1)
        except (TypeError, ValueError):
            scale = 1.0
        w, h = w / scale, h / scale
        if int(m.fields.get("transform", 0) or 0) % 2 == 1:
            w, h = h, w
        return w, h

    @staticmethod
    def _mon_pos(m: Monitor, fallback_x: float) -> tuple[float, float]:
        mm = re.match(r"(-?\d+)x(-?\d+)", str(m.fields.get("position", "")))
        return (float(mm.group(1)), float(mm.group(2))) if mm else (fallback_x, 0.0)

    def _mon_layout(self) -> list[tuple[Monitor, float, float, float, float]]:
        layout, x = [], 0.0
        for m in self._mon_rows:
            if not m.output or m.fields.get("disabled"):
                continue
            w, h = self._mon_size(m)
            px, py = self._mon_pos(m, x)
            layout.append((m, px, py, w, h))
            x = px + w
        return layout

    def _draw_monitors(self, override: Optional[dict[int, tuple[float, float]]] = None) -> None:
        c = self.mon_canvas
        c.delete("all")
        layout = self._mon_layout()
        if not layout:
            c.create_text(20, 20, anchor="nw", fill="white",
                          text="No configured monitors (add one below).")
            self._mon_rects = []
            return
        if override:
            layout = [(m, override.get(id(m), (x, y))[0],
                       override.get(id(m), (x, y))[1], w, h)
                      for (m, x, y, w, h) in layout]
        min_x = min(x for _m, x, _y, _w, _h in layout)
        min_y = min(y for _m, _x, y, _w, _h in layout)
        max_x = max(x + w for _m, x, _y, w, _h in layout)
        max_y = max(y + h for _m, _x, y, _w, h in layout)
        cw = max(c.winfo_width(), 400) - 24
        ch = 240 - 24
        s = min(cw / max(max_x - min_x, 1), ch / max(max_y - min_y, 1))
        self._mon_scale, self._mon_origin = s, (min_x, min_y)
        sel = self.mon_tree.selection()
        sel_idx = self.mon_tree.index(sel[0]) if sel else -1
        self._mon_rects = []
        for m, x, y, w, h in layout:
            x0, y0 = 12 + (x - min_x) * s, 12 + (y - min_y) * s
            x1, y1 = x0 + w * s, y0 + h * s
            idx = self._mon_rows.index(m)
            fill = "#3a6ea5" if idx == sel_idx else "#444444"
            c.create_rectangle(x0, y0, x1, y1, fill=fill, outline="white")
            c.create_text((x0 + x1) / 2, (y0 + y1) / 2, fill="white",
                          text=f"{m.output}\n{m.fields.get('mode', '')}\n"
                               f"{int(x)}x{int(y)}", justify="center")
            self._mon_rects.append((m, x0, y0, x1, y1, x, y, w, h))

    def _mon_press(self, event) -> None:
        for m, x0, y0, x1, y1, x, y, w, h in getattr(self, "_mon_rects", []):
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                self._drag = {"mon": m, "dx": event.x, "dy": event.y,
                              "x": x, "y": y, "w": w, "h": h}
                idx = self._mon_rows.index(m)
                self.mon_tree.selection_set(self.mon_tree.get_children()[idx])
                return

    def _snap(self, mon: Monitor, x: float, y: float, w: float, h: float):
        threshold = 60.0
        for m, ox, oy, ow, oh in self._mon_layout():
            if m is mon:
                continue
            for cand in (ox - w, ox + ow, ox):
                if abs(x - cand) < threshold:
                    x = cand
            for cand in (oy - h, oy + oh, oy):
                if abs(y - cand) < threshold:
                    y = cand
        return x, y

    def _mon_drag(self, event) -> None:
        if not self._drag:
            return
        d = self._drag
        s = self._mon_scale
        x = d["x"] + (event.x - d["dx"]) / s
        y = d["y"] + (event.y - d["dy"]) / s
        x, y = self._snap(d["mon"], x, y, d["w"], d["h"])
        d["new"] = (round(x), round(y))
        self._draw_monitors({id(d["mon"]): (x, y)})

    def _mon_release(self, _event) -> None:
        if not self._drag or "new" not in self._drag:
            self._drag = None
            return
        mon, (x, y) = self._drag["mon"], self._drag["new"]
        self._drag = None
        fields = dict(mon.fields)
        fields["position"] = f"{x}x{y}"
        self.project.edit_monitor(mon, fields)
        self.refresh_all()
        self.nb.select(self.mon_tab)

    def _selected_monitor(self) -> Optional[Monitor]:
        sel = self.mon_tree.selection()
        return self._mon_rows[self.mon_tree.index(sel[0])] if sel else None

    def _edit_selected_monitor(self) -> None:
        m = self._selected_monitor()
        if m:
            self._monitor_dialog(m)

    def _delete_selected_monitor(self) -> None:
        m = self._selected_monitor()
        if m and messagebox.askyesno("Delete monitor", f"Delete {m.output}?"):
            self.project.delete_statement(m.doc, m.stmt)
            self.refresh_all(); self.nb.select(self.mon_tab)

    def _test_monitor_live(self) -> None:
        m = self._selected_monitor()
        if not m:
            return
        if not hyprctl.available():
            messagebox.showinfo("hyprutility", "hyprctl not available.")
            return
        code = self.project.monitor_lua(m.fields, m.raw_fields)
        if messagebox.askyesno("Test live", f"Apply now via hyprctl eval?\n\n{code}"):
            result = hyprctl.eval_lua(code)
            messagebox.showinfo("hyprutility",
                                "Applied (check your displays)."
                                if result is not None else
                                "hyprctl eval failed — is Hyprland running?")

    def _monitor_dialog(self, mon: Optional[Monitor]) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("Edit monitor" if mon else "Add monitor")
        dlg.transient(self.root); dlg.grab_set()
        live = hyprctl.monitors()
        live_names = [str(m.get("name")) for m in live]
        live_modes = sorted({mode for m in live
                             for mode in m.get("availableModes", [])})
        vars_: dict[str, tk.Variable] = {}
        fields = mon.fields if mon else {"mode": "preferred",
                                         "position": "auto", "scale": 1}
        for row, name in enumerate(MONITOR_FIELDS):
            ttk.Label(dlg, text=name).grid(row=row, column=0, sticky="w", padx=6, pady=3)
            if name == "disabled":
                var: tk.Variable = tk.BooleanVar(value=bool(fields.get(name)))
                ttk.Checkbutton(dlg, variable=var).grid(row=row, column=1, sticky="w")
            else:
                var = tk.StringVar(value=str(fields.get(name, "")))
                values = live_names if name == "output" else \
                    live_modes if name == "mode" else []
                ttk.Combobox(dlg, textvariable=var, values=values,
                             width=34).grid(row=row, column=1, sticky="ew", padx=6)
            vars_[name] = var
        if live:
            ttk.Label(dlg, text="Live outputs: " + ", ".join(live_names)).grid(
                row=len(MONITOR_FIELDS), column=0, columnspan=2, padx=6)
        def ok():
            out: dict[str, Any] = {}
            for name in MONITOR_FIELDS:
                v = vars_[name].get()
                if name == "disabled":
                    if v:
                        out[name] = True
                elif str(v).strip() == "":
                    continue
                elif name in ("transform", "vrr", "bitdepth"):
                    out[name] = int(float(str(v)))
                elif name == "scale":
                    out[name] = float(str(v)) if str(v) != "auto" else "auto"
                    if out[name] == int(out[name]) if isinstance(out[name], float) else False:
                        out[name] = int(out[name])
                else:
                    out[name] = str(v).strip()
            if mon:
                merged = dict(mon.fields); merged.update(out)
                if not out.get("disabled"):
                    merged.pop("disabled", None)
                self.project.edit_monitor(mon, merged)
            else:
                self.project.add_monitor(out)
            dlg.destroy(); self.refresh_all(); self.nb.select(self.mon_tab)
        btns = ttk.Frame(dlg)
        btns.grid(row=len(MONITOR_FIELDS) + 1, column=0, columnspan=2, pady=6)
        ttk.Button(btns, text="OK", command=ok).pack(side="left", padx=4)
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="left")

    # -- config sections ---------------------------------------------------
    def _build_config_tab(self, frame, fields) -> None:
        self._clear(frame)
        values = self.project.config_values()
        canvas = tk.Canvas(frame, highlightthickness=0)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>",
                   lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        vars_: dict[tuple[str, str, str], tk.Variable] = {}
        for row, (section, key, label, typ) in enumerate(fields):
            current = values.get(section, {}).get(key, "")
            ttk.Label(inner, text=f"{label}  [{section}.{key}]").grid(
                row=row, column=0, sticky="w", padx=6, pady=3)
            if typ == "bool":
                var: tk.Variable = tk.BooleanVar(value=bool(current))
                ttk.Checkbutton(inner, variable=var).grid(row=row, column=1, sticky="w")
            elif typ.startswith("choice:"):
                var = tk.StringVar(value=str(current))
                ttk.Combobox(inner, textvariable=var, width=24,
                             values=typ.split(":", 1)[1].split(",")).grid(
                                 row=row, column=1, sticky="w")
            else:
                var = tk.StringVar(value=str(current))
                ttk.Entry(inner, textvariable=var, width=26).grid(row=row, column=1, sticky="w")
            vars_[(section, key, typ)] = var
        def apply():
            try:
                for (section, key, typ), var in vars_.items():
                    raw = var.get()
                    if typ != "bool" and str(raw).strip() == "":
                        continue
                    value = bool(raw) if typ == "bool" else _coerce(str(raw), typ)
                    current = self.project.config_values().get(section, {}).get(key)
                    if current != value:
                        self.project.set_config(section, key, value)
            except ValueError as exc:
                messagebox.showerror("hyprutility", f"Invalid value: {exc}")
                return
            self.refresh_all()
            self._set_status("settings staged — Save to write")
        ttk.Button(inner, text="Apply to pending changes", command=apply).grid(
            row=len(fields), column=0, columnspan=2, pady=8)

    # -- rules -------------------------------------------------------------
    def _build_rules(self, frame, kind: str) -> None:
        self._clear(frame)
        rows = self.project.rules(kind)
        if kind == "window_rule":
            cols, widths = ["Name", "Match", "Effects", "File"], [140, 300, 340, 160]
            def fmt(f):
                match = f.get("match", {})
                effects = {k: v for k, v in f.items() if k not in ("match", "name")}
                return (f.get("name", ""), str(match), str(effects))
        else:
            cols, widths = ["Workspace", "Monitor", "Rules", "File"], [140, 160, 380, 160]
            def fmt(f):
                rest = {k: v for k, v in f.items()
                        if k not in ("workspace", "monitor")}
                return (f.get("workspace", ""), f.get("monitor", ""), str(rest))
        tree = self._tree(frame, cols, widths)
        for doc, _st, fields in rows:
            tree.insert("", "end", values=(*fmt(fields), doc.rel))
        btns = ttk.Frame(frame); btns.pack(fill="x", pady=4)
        def selected():
            sel = tree.selection()
            return rows[tree.index(sel[0])] if sel else None
        def edit():
            item = selected()
            if item:
                self._rule_dialog(kind, item)
        def delete():
            item = selected()
            if item and messagebox.askyesno("Delete rule", "Delete this rule?"):
                self.project.delete_statement(item[0], item[1])
                self.refresh_all()
        for label, cmd in [("Add…", lambda: self._rule_dialog(kind, None)),
                           ("Edit…", edit), ("Delete", delete)]:
            ttk.Button(btns, text=label, command=cmd).pack(side="left", padx=2)
        tree.bind("<Double-1>", lambda _e: edit())

    def _rule_dialog(self, kind: str, item) -> None:
        """Common fields as entries + an 'extra (raw Lua table entries)'
        escape hatch so nothing the parser understood is lost."""
        from .luaparse import RawLua
        dlg = tk.Toplevel(self.root)
        dlg.title(("Edit " if item else "Add ") + kind.replace("_", " "))
        dlg.transient(self.root); dlg.grab_set()
        fields = dict(item[2]) if item else {}
        if kind == "window_rule":
            match = fields.get("match", {}) if isinstance(fields.get("match"), dict) else {}
            spec = [("name", "Name (optional)", str(fields.get("name", ""))),
                    ("match_class", "Match class (regex)", str(match.get("class", ""))),
                    ("match_title", "Match title (regex)", str(match.get("title", ""))),
                    ("float", "Float (true/false)", str(fields.get("float", ""))),
                    ("center", "Center (true/false)", str(fields.get("center", ""))),
                    ("pin", "Pin (true/false)", str(fields.get("pin", ""))),
                    ("workspace", "Open on workspace", str(fields.get("workspace", ""))),
                    ("opacity", "Opacity", str(fields.get("opacity", "")))]
            known = {"name", "match", "float", "center", "pin", "workspace", "opacity"}
        else:
            spec = [("workspace", "Workspace (id/name/selector)", str(fields.get("workspace", ""))),
                    ("monitor", "Monitor", str(fields.get("monitor", ""))),
                    ("default", "Default for monitor (true/false)", str(fields.get("default", ""))),
                    ("gaps_in", "gaps_in", str(fields.get("gaps_in", ""))),
                    ("gaps_out", "gaps_out", str(fields.get("gaps_out", ""))),
                    ("layout", "Layout", str(fields.get("layout", ""))),
                    ("on_created_empty", "Command on created empty",
                     str(fields.get("on_created_empty", "")))]
            known = {s[0] for s in spec}
        extra = {k: v for k, v in fields.items() if k not in known}
        if kind == "window_rule" and isinstance(fields.get("match"), dict):
            extra_match = {k: v for k, v in fields["match"].items()
                           if k not in ("class", "title")}
            if extra_match:
                extra["_match_extra"] = extra_match
        vars_ = {}
        for row, (key, label, value) in enumerate(spec):
            ttk.Label(dlg, text=label).grid(row=row, column=0, sticky="w", padx=6, pady=3)
            var = tk.StringVar(value=value)
            ttk.Entry(dlg, textvariable=var, width=44).grid(row=row, column=1, padx=6)
            vars_[key] = var
        if extra:
            ttk.Label(dlg, text=f"Other fields preserved as-is: {extra}").grid(
                row=len(spec), column=0, columnspan=2, padx=6)
        def parse_scalar(text: str) -> Any:
            text = text.strip()
            if text.lower() in ("true", "false"):
                return text.lower() == "true"
            if re.fullmatch(r"-?\d+", text):
                return int(text)
            if re.fullmatch(r"-?\d*\.\d+", text):
                return float(text)
            return text
        def ok():
            out: dict[str, Any] = {k: v for k, v in extra.items()
                                   if k != "_match_extra"}
            if kind == "window_rule":
                match_out = dict(extra.get("_match_extra", {}))
                if vars_["match_class"].get().strip():
                    match_out["class"] = vars_["match_class"].get().strip()
                if vars_["match_title"].get().strip():
                    match_out["title"] = vars_["match_title"].get().strip()
                if vars_["name"].get().strip():
                    out = {"name": vars_["name"].get().strip(), **out}
                out["match"] = match_out
                for key in ("float", "center", "pin", "workspace", "opacity"):
                    if vars_[key].get().strip():
                        out[key] = parse_scalar(vars_[key].get())
            else:
                for key, _label, _v in spec:
                    if vars_[key].get().strip():
                        out[key] = parse_scalar(vars_[key].get())
            if item:
                self.project.edit_rule(item[0], item[1], kind, out)
            else:
                self.project.add_rule(kind, out)
            dlg.destroy(); self.refresh_all()
        btns = ttk.Frame(dlg)
        btns.grid(row=len(spec) + 1, column=0, columnspan=2, pady=6)
        ttk.Button(btns, text="OK", command=ok).pack(side="left", padx=4)
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="left")

    # -- env / autostart ----------------------------------------------------
    def _build_env(self) -> None:
        frame = self.env_tab
        self._clear(frame)
        ttk.Label(frame, text="Environment variables (hl.env)").pack(anchor="w")
        env_rows = self.project.env_vars()
        env_tree = self._tree(frame, ["Name", "Value", "File"], [240, 380, 200])
        env_tree.pack_configure(expand=False)
        for doc, _st, name, value in env_rows:
            env_tree.insert("", "end", values=(name, value, doc.rel))
        ttk.Label(frame, text="Autostart commands (hl.on \"hyprland.start\")").pack(anchor="w", pady=(8, 0))
        auto_rows = self.project.autostart()
        auto_tree = self._tree(frame, ["Command", "File"], [620, 200])
        auto_tree.pack_configure(expand=False)
        for doc, _st, cmd in auto_rows:
            auto_tree.insert("", "end", values=(cmd, doc.rel))
        btns = ttk.Frame(frame); btns.pack(fill="x", pady=4)
        def simple_dialog(title, labels, initial, on_ok):
            dlg = tk.Toplevel(self.root); dlg.title(title)
            dlg.transient(self.root); dlg.grab_set()
            vs = []
            for row, (label, value) in enumerate(zip(labels, initial)):
                ttk.Label(dlg, text=label).grid(row=row, column=0, sticky="w", padx=6, pady=3)
                var = tk.StringVar(value=value)
                ttk.Entry(dlg, textvariable=var, width=52).grid(row=row, column=1, padx=6)
                vs.append(var)
            def ok():
                on_ok([v.get() for v in vs]); dlg.destroy(); self.refresh_all()
            b = ttk.Frame(dlg); b.grid(row=len(labels), column=0, columnspan=2, pady=6)
            ttk.Button(b, text="OK", command=ok).pack(side="left", padx=4)
            ttk.Button(b, text="Cancel", command=dlg.destroy).pack(side="left")
        def env_sel():
            sel = env_tree.selection()
            return env_rows[env_tree.index(sel[0])] if sel else None
        def auto_sel():
            sel = auto_tree.selection()
            return auto_rows[auto_tree.index(sel[0])] if sel else None
        actions: list[tuple[str, Callable[[], None]]] = [
            ("Add env…", lambda: simple_dialog(
                "Add env var", ["Name", "Value"], ["", ""],
                lambda v: self.project.add_env(v[0], v[1]))),
            ("Edit env…", lambda: env_sel() and simple_dialog(
                "Edit env var", ["Name", "Value"],
                [env_sel()[2], env_sel()[3]],
                lambda v: self.project.edit_env(env_sel()[0], env_sel()[1], v[0], v[1]))),
            ("Delete env", lambda: env_sel() and (
                self.project.delete_statement(env_sel()[0], env_sel()[1]),
                self.refresh_all())),
            ("Add autostart…", lambda: simple_dialog(
                "Add autostart command", ["Command"], [""],
                lambda v: self.project.add_autostart(v[0]))),
            ("Edit autostart…", lambda: auto_sel() and simple_dialog(
                "Edit autostart command", ["Command"], [auto_sel()[2]],
                lambda v: self.project.edit_autostart(auto_sel()[0], auto_sel()[1], v[0]))),
            ("Delete autostart", lambda: auto_sel() and (
                self.project.delete_statement(auto_sel()[0], auto_sel()[1]),
                self.refresh_all())),
        ]
        for label, cmd in actions:
            ttk.Button(btns, text=label, command=cmd).pack(side="left", padx=2)

    # -- files --------------------------------------------------------------
    def _build_files(self) -> None:
        frame = self.files_tab
        self._clear(frame)
        tree = self._tree(frame, ["File", "Statements", "Unsaved changes"],
                          [420, 140, 180])
        for d in self.project.documents:
            tree.insert("", "end", values=(
                d.rel, len(d.statements), "yes" if d.dirty else ""))
        ttk.Label(frame, text="Backups (newest first):").pack(anchor="w", pady=(8, 0))
        backups = self.project.list_backups()
        backup_tree = self._tree(frame, ["Backup"], [620])
        backup_tree.pack_configure(expand=False)
        for b in backups:
            backup_tree.insert("", "end", values=(b.name,))
        btns = ttk.Frame(frame); btns.pack(fill="x", pady=4)
        def open_file():
            sel = tree.selection()
            if not sel:
                return
            doc = self.project.documents[tree.index(sel[0])]
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            try:
                subprocess.Popen([opener, str(doc.path)])
            except OSError as exc:
                messagebox.showerror("hyprutility", str(exc))
        def backup_now():
            dest = self.project.backup()
            messagebox.showinfo("hyprutility",
                                f"Backup written to {dest}" if dest
                                else "Nothing to back up.")
            self.refresh_all()
        def restore():
            sel = backup_tree.selection()
            if not sel:
                return
            target = backups[backup_tree.index(sel[0])]
            if messagebox.askyesno("Restore backup",
                                   f"Restore config files from {target.name}? "
                                   "Current files will be backed up first."):
                self.project.backup()
                restored = self.project.restore_backup(target)
                messagebox.showinfo("hyprutility",
                                    "Restored: " + ", ".join(restored))
                self.refresh_all()
        for label, cmd in [("Open in editor", open_file),
                           ("Back up now", backup_now),
                           ("Restore selected backup", restore)]:
            ttk.Button(btns, text=label, command=cmd).pack(side="left", padx=2)

    # -- toolbar actions -----------------------------------------------------
    def save(self) -> None:
        diff = self.project.diff()
        if not diff:
            messagebox.showinfo("hyprutility", "No unsaved changes.")
            return
        dlg = tk.Toplevel(self.root)
        dlg.title("Review changes before saving")
        dlg.geometry("820x520"); dlg.transient(self.root); dlg.grab_set()
        text = tk.Text(dlg, wrap="none", font=("monospace", 10))
        text.insert("1.0", diff)
        text.configure(state="disabled")
        text.pack(fill="both", expand=True)
        ttk.Label(dlg, text="A timestamped backup of every touched file is "
                            "made before writing.").pack(anchor="w", padx=6)
        def confirm():
            written, backup_dir = self.project.save()
            dlg.destroy()
            self.refresh_all()
            self._set_status(f"saved {', '.join(written)}"
                             + (f" · backup {backup_dir}" if backup_dir else ""))
            if hyprctl.available() and messagebox.askyesno(
                    "hyprutility", "Saved. Reload Hyprland config now "
                                   "(hyprctl reload)?"):
                self.hypr_reload()
        btns = ttk.Frame(dlg); btns.pack(pady=6)
        ttk.Button(btns, text="Save changes", command=confirm).pack(side="left", padx=4)
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="left")

    def discard(self) -> None:
        if self.project.dirty_documents() and not messagebox.askyesno(
                "hyprutility", "Discard unsaved changes?"):
            return
        self.project.reload()
        self.refresh_all()

    def check(self) -> None:
        problems = self.project.check()
        if hyprctl.available():
            errs = hyprctl.config_errors()
            if errs:
                problems.append(("error", f"hyprctl configerrors: {errs}"))
        messagebox.showinfo(
            "Config check",
            "\n".join(f"{level.upper()}: {msg}" for level, msg in problems)
            or "No problems found.")

    def hypr_reload(self) -> None:
        if not hyprctl.available():
            messagebox.showinfo("hyprutility",
                                "hyprctl not available (Hyprland not running?).")
            return
        ok = hyprctl.reload_config()
        errs = hyprctl.config_errors() if ok else None
        messagebox.showinfo("hyprutility",
                            ("Reloaded." + (f"\nConfig errors:\n{errs}" if errs else ""))
                            if ok else "hyprctl reload failed.")


def run_gui(config_dir: Path) -> int:
    if tk is None:
        print("Tkinter is not available. Install it, e.g. on Arch/CachyOS: "
              "sudo pacman -S tk", file=sys.stderr)
        return 1
    root = tk.Tk()
    App(root, Path(config_dir))
    root.mainloop()
    return 0
