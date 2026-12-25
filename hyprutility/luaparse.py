"""A small, non-executing parser for the Lua subset used in Hyprland configs.

Design goal: round-trip safety.  We never re-serialise a whole file; we only
record the exact character spans of statements we understand
(``hl.bind(...)``, ``hl.monitor({...})``, ``hl.config({...})``, assignments,
...) so an edit replaces just that span and every other byte -- comments,
unknown Lua, formatting -- is preserved verbatim.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

# --------------------------------------------------------------------------
# Low level scanning helpers
# --------------------------------------------------------------------------

def mask_ranges(text: str) -> list[tuple[int, int]]:
    """Ranges of strings and comments (where keywords must be ignored)."""
    ranges: list[tuple[int, int]] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == c or text[j] == "\n":
                    break
                j += 1
            ranges.append((i, min(j + 1, n)))
            i = j + 1
        elif text.startswith("--[[", i):
            j = text.find("]]", i + 4)
            j = n if j == -1 else j + 2
            ranges.append((i, j))
            i = j
        elif text.startswith("--", i):
            j = text.find("\n", i)
            j = n if j == -1 else j
            ranges.append((i, j))
            i = j
        elif text.startswith("[[", i):
            j = text.find("]]", i + 2)
            j = n if j == -1 else j + 2
            ranges.append((i, j))
            i = j
        else:
            i += 1
    return ranges


def _in_ranges(ranges: list[tuple[int, int]], pos: int) -> bool:
    for a, b in ranges:
        if a <= pos < b:
            return True
        if a > pos:
            break
    return False


def skip_ws(text: str, i: int, end: int) -> int:
    while i < end:
        if text[i] in " \t\r\n":
            i += 1
        elif text.startswith("--", i):
            if text.startswith("--[[", i):
                j = text.find("]]", i + 4)
                i = end if j == -1 else j + 2
            else:
                j = text.find("\n", i, end)
                i = end if j == -1 else j + 1
        else:
            break
    return i


def find_balanced_end(text: str, open_pos: int, end: int | None = None) -> int:
    """Index just past the bracket matching text[open_pos] ( ( { [ )."""
    end = len(text) if end is None else end
    pairs = {"(": ")", "{": "}", "[": "]"}
    stack = [pairs[text[open_pos]]]
    ranges = mask_ranges(text[open_pos:end])
    i = open_pos + 1
    while i < end and stack:
        if _in_ranges(ranges, i - open_pos):
            i += 1
            continue
        c = text[i]
        if c in pairs:
            stack.append(pairs[c])
        elif c == stack[-1]:
            stack.pop()
            if not stack:
                return i + 1
        i += 1
    return end  # unbalanced: consume to end (check() reports it)


def split_top_level(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Split text[start:end] on top-level commas -> trimmed spans."""
    ranges = mask_ranges(text[start:end])
    parts, depth, seg = [], 0, start
    i = start
    while i < end:
        if _in_ranges(ranges, i - start):
            i += 1
            continue
        c = text[i]
        if c in "({[":
            depth += 1
        elif c in ")}]":
            depth -= 1
        elif c == "," and depth == 0:
            parts.append((seg, i))
            seg = i + 1
        i += 1
    parts.append((seg, end))
    out = []
    for a, b in parts:
        a = skip_ws(text, a, b)
        while b > a and text[b - 1] in " \t\r\n":
            b -= 1
        if a < b:
            out.append((a, b))
    return out


# --------------------------------------------------------------------------
# Lua values
# --------------------------------------------------------------------------

@dataclass
class TableEntry:
    key: Optional[str]          # None for positional entries
    value: "LuaValue"
    start: int                  # span of `key = value` (or value)
    end: int


@dataclass
class LuaValue:
    kind: str                   # string|number|bool|nil|table|expr
    value: Any = None           # python value (dict for tables w/ named keys)
    raw: str = ""
    start: int = 0
    end: int = 0
    entries: list[TableEntry] = field(default_factory=list)  # tables only
    resolved: Any = None        # expr resolved via variables, if possible

    def as_python(self) -> Any:
        if self.kind == "table":
            return self.value
        if self.kind == "expr":
            return self.resolved
        return self.value

    def entry(self, key: str) -> Optional[TableEntry]:
        for e in self.entries:
            if e.key == key:
                return e
        return None


_STRING_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', re.S)
_NUMBER_RE = re.compile(r"-?(?:0[xX][0-9a-fA-F]+|\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+)")
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")


def unquote(raw: str) -> str:
    if raw.startswith("[[") and raw.endswith("]]"):
        return raw[2:-2]
    body = raw[1:-1]
    return (body.replace("\\n", "\n").replace("\\t", "\t")
            .replace('\\"', '"').replace("\\'", "'").replace("\\\\", "\\"))


def lua_str(s: str) -> str:
    esc = (str(s).replace("\\", "\\\\").replace('"', '\\"')
           .replace("\n", "\\n").replace("\t", "\\t"))
    return f'"{esc}"'


def lua_repr(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return "nil"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, RawLua):
        return v.code
    if isinstance(v, dict):
        inner = ", ".join(f"{k} = {lua_repr(val)}" for k, val in v.items())
        return "{ " + inner + " }" if inner else "{}"
    if isinstance(v, (list, tuple)):
        return "{ " + ", ".join(lua_repr(x) for x in v) + " }"
    return lua_str(str(v))


class RawLua:
    """A verbatim Lua expression to emit as-is (e.g. a variable name)."""
    def __init__(self, code: str):
        self.code = code
    def __repr__(self):
        return f"RawLua({self.code!r})"
    def __eq__(self, other):
        return isinstance(other, RawLua) and other.code == self.code
    def __hash__(self):
        return hash(self.code)


def resolve_expr(raw: str, variables: dict[str, Any]) -> Any:
    """Resolve `ident`, `"a" .. ident .. "b"` concatenations if possible."""
    raw = raw.strip()
    if raw in variables:
        return variables[raw]
    parts = re.split(r"\.\.", raw)
    if len(parts) > 1:
        out = []
        for p in parts:
            p = p.strip()
            if _STRING_RE.fullmatch(p):
                out.append(unquote(p))
            elif p in variables and isinstance(variables[p], str):
                out.append(variables[p])
            else:
                return None
        return "".join(out)
    return None


def parse_value(text: str, start: int, end: int,
                variables: dict[str, Any] | None = None) -> LuaValue:
    variables = variables or {}
    i = skip_ws(text, start, end)
    if i >= end:
        return LuaValue("nil", None, "", i, i)
    c = text[i]
    # string (possibly concatenated with ..)
    m = _STRING_RE.match(text, i, end)
    if m or text.startswith("[[", i):
        if text.startswith("[[", i):
            j = text.find("]]", i + 2, end)
            j = end if j == -1 else j + 2
            raw = text[i:j]
        else:
            j, raw = m.end(), m.group(0)
        k = skip_ws(text, j, end)
        if text.startswith("..", k):  # concatenation expression
            return _parse_expr(text, i, end, variables)
        return LuaValue("string", unquote(raw), raw, i, j)
    if c == "{":
        j = find_balanced_end(text, i, end)
        entries: list[TableEntry] = []
        value: dict[str, Any] = {}
        positional: list[Any] = []
        for a, b in split_top_level(text, i + 1, j - 1):
            km = re.match(r"([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)", text[a:b])
            if km:
                vstart = a + km.end()
                val = parse_value(text, vstart, b, variables)
                entries.append(TableEntry(km.group(1), val, a, b))
                value[km.group(1)] = val.as_python()
            else:
                val = parse_value(text, a, b, variables)
                entries.append(TableEntry(None, val, a, b))
                positional.append(val.as_python())
        if positional and not value:
            value = positional  # type: ignore[assignment]
        elif positional:
            value["_positional"] = positional
        return LuaValue("table", value, text[i:j], i, j, entries)
    for word, val in (("true", True), ("false", False), ("nil", None)):
        if text.startswith(word, i) and not re.match(r"[A-Za-z0-9_]", text[i + len(word):i + len(word) + 1] or " "):
            k = skip_ws(text, i + len(word), end)
            if text.startswith("..", k):
                return _parse_expr(text, i, end, variables)
            kind = "bool" if isinstance(val, bool) else "nil"
            return LuaValue(kind, val, word, i, i + len(word))
    m = _NUMBER_RE.match(text, i, end)
    if m and (c.isdigit() or c in "-."):
        raw = m.group(0)
        try:
            num: Any = int(raw, 0) if re.fullmatch(r"-?0[xX][0-9a-fA-F]+|-?\d+", raw) else float(raw)
        except ValueError:
            num = float(raw)
        return LuaValue("number", num, raw, i, m.end())
    return _parse_expr(text, i, end, variables)


def _parse_expr(text: str, start: int, end: int, variables: dict[str, Any]) -> LuaValue:
    raw = text[start:end].strip()
    return LuaValue("expr", None, raw, start, end,
                    resolved=resolve_expr(raw, variables))


# --------------------------------------------------------------------------
# Statements
# --------------------------------------------------------------------------

HL_CALLS = ("bind", "unbind", "monitor", "config", "window_rule",
            "workspace_rule", "layer_rule", "env", "on", "device",
            "curve", "animation", "exec_cmd", "exec_raw")
_CALL_RE = re.compile(r"\bhl\.(" + "|".join(HL_CALLS) + r")\s*\(")
_ASSIGN_RE = re.compile(
    r"(?m)^[ \t]{0,3}(local[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)[ \t]*=(?!=)[ \t]*")
_REQUIRE_RE = re.compile(r"\brequire\s*\(\s*([\"'])(.*?)\1\s*\)")


@dataclass
class Statement:
    kind: str            # bind|monitor|config|window_rule|...|assign|require|autostart
    start: int
    end: int             # span in the document text (whole statement)
    args: list[LuaValue] = field(default_factory=list)
    arg_spans: list[tuple[int, int]] = field(default_factory=list)
    name: str = ""       # assign: variable name; on: event name
    raw: str = ""

    def table(self, idx: int = 0) -> Optional[LuaValue]:
        if idx < len(self.args) and self.args[idx].kind == "table":
            return self.args[idx]
        return None


def _depth_at(text: str, pos: int, ranges: list[tuple[int, int]]) -> int:
    depth = 0
    for i in range(pos):
        if _in_ranges(ranges, i):
            continue
        if text[i] in "({[":
            depth += 1
        elif text[i] in ")}]":
            depth -= 1
    return depth


def extract_variables(text: str) -> dict[str, Any]:
    """Top-level `NAME = value` / `local name = value` with literal values."""
    ranges = mask_ranges(text)
    out: dict[str, Any] = {}
    for m in _ASSIGN_RE.finditer(text):
        if _in_ranges(ranges, m.start()) or _depth_at(text, m.start(), ranges) != 0:
            continue
        # value runs to end of line (assignments we care about are one-liners;
        # multi-line tables are handled by parse_statements for editing)
        line_end = text.find("\n", m.end())
        line_end = len(text) if line_end == -1 else line_end
        val = parse_value(text, m.end(), line_end, out)
        if val.kind in ("string", "number", "bool"):
            out[m.group(2)] = val.value
        elif val.kind == "expr" and val.resolved is not None:
            out[m.group(2)] = val.resolved
    return out


def parse_statements(text: str,
                     variables: dict[str, Any] | None = None) -> list[Statement]:
    variables = variables or {}
    ranges = mask_ranges(text)
    stmts: list[Statement] = []
    on_ranges: list[tuple[int, int]] = []   # hl.on("hyprland.start", ...) spans

    # assignments + requires (top level only)
    for m in _ASSIGN_RE.finditer(text):
        if _in_ranges(ranges, m.start()) or _depth_at(text, m.start(), ranges) != 0:
            continue
        line_end = text.find("\n", m.end())
        line_end = len(text) if line_end == -1 else line_end
        # multi-line table assignment: extend to balanced end
        vstart = skip_ws(text, m.end(), line_end)
        if vstart < line_end and text[vstart] == "{":
            line_end = find_balanced_end(text, vstart)
        val = parse_value(text, m.end(), line_end, variables)
        stmts.append(Statement("assign", m.start(), line_end, [val],
                               [(val.start, val.end)], name=m.group(2),
                               raw=text[m.start():line_end]))
    for m in _REQUIRE_RE.finditer(text):
        if not _in_ranges(ranges, m.start()):
            stmts.append(Statement("require", m.start(), m.end(), [],
                                   [], name=m.group(2), raw=m.group(0)))

    i = 0
    while True:
        m = _CALL_RE.search(text, i)
        if not m:
            break
        if _in_ranges(ranges, m.start()):
            i = m.end()
            continue
        kind = m.group(1)
        open_pos = m.end() - 1
        close_end = find_balanced_end(text, open_pos)
        arg_spans = split_top_level(text, open_pos + 1, close_end - 1)
        args = [parse_value(text, a, b, variables) for a, b in arg_spans]
        stmt_kind = kind
        name = ""
        if kind == "on":
            if args and args[0].kind == "string":
                name = args[0].value
            if name == "hyprland.start":
                on_ranges.append((m.start(), close_end))
            stmts.append(Statement("on", m.start(), close_end, args,
                                   arg_spans, name=name,
                                   raw=text[m.start():close_end]))
            i = open_pos + 1   # scan inside for autostart exec_cmd
            continue
        if kind in ("exec_cmd", "exec_raw") and any(a <= m.start() < b for a, b in on_ranges):
            stmt_kind = "autostart"
        stmts.append(Statement(stmt_kind, m.start(), close_end, args,
                               arg_spans, name=name,
                               raw=text[m.start():close_end]))
        i = close_end
    stmts.sort(key=lambda s: s.start)
    return stmts


def balanced_ok(text: str) -> bool:
    ranges = mask_ranges(text)
    stack: list[str] = []
    pairs = {"(": ")", "{": "}", "[": "]"}
    for i, c in enumerate(text):
        if _in_ranges(ranges, i):
            continue
        if c in pairs:
            stack.append(pairs[c])
        elif c in ")}]":
            if not stack or stack.pop() != c:
                return False
    return not stack
