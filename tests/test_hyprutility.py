import shutil
import tempfile
import unittest
from pathlib import Path

from hyprutility.luaparse import balanced_ok, parse_statements, extract_variables
from hyprutility.model import Project, bind_lua, classify_dispatcher, dispatcher_lua

FIXTURE = Path(__file__).parent / "fixtures" / "cachy"


class ProjectTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.config = self.tmp / "hypr"
        shutil.copytree(FIXTURE, self.config)
        self.project = Project(self.config)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def read(self, rel):
        return (self.config / rel).read_text()


class TestParsing(ProjectTestCase):
    def test_variables_resolved(self):
        self.assertEqual(self.project.variables["PRIMARY_MONITOR"], "DP-1")
        self.assertEqual(self.project.variables["MONITOR2"], "HDMI-A-1")
        self.assertEqual(self.project.variables["TERMINAL"], "kitty")

    def test_binds_parsed_with_variable_keys_and_commands(self):
        binds = {b.keys: b for b in self.project.binds()}
        self.assertIn("SUPER + Return", binds)          # mod .. " + Return"
        self.assertEqual(binds["SUPER + Return"].action, "exec")
        self.assertEqual(binds["SUPER + Return"].param, "kitty")  # TERMINAL
        self.assertEqual(binds["SUPER + Return"].description, "Terminal")
        self.assertEqual(binds["SUPER + Z"].param,
                         "noctalia-shell ipc call settings toggle")
        self.assertEqual(binds["SUPER + Q"].action, "close")
        self.assertEqual(binds["SUPER + left"].action, "focus_dir")
        self.assertEqual(binds["SUPER + left"].param, "left")
        self.assertEqual(binds["SUPER + 1"].action, "focus_ws")
        self.assertEqual(binds["SUPER + SHIFT + 1"].action, "move_ws")
        self.assertEqual(binds["SUPER + S"].action, "toggle_special")
        self.assertTrue(binds["XF86AudioRaiseVolume"].flags["locked"])
        self.assertTrue(binds["XF86AudioRaiseVolume"].flags["repeating"])
        self.assertTrue(binds["SUPER + mouse:272"].flags["mouse"])

    def test_function_bind_is_read_only(self):
        tab = [b for b in self.project.binds() if b.keys == "SUPER + Tab"][0]
        self.assertFalse(tab.editable)
        with self.assertRaises(ValueError):
            self.project.edit_bind(tab, "SUPER + Tab", "cycle_next", "")

    def test_monitors_parsed(self):
        mons = self.project.monitors()
        self.assertEqual([m.output for m in mons], ["DP-1", "HDMI-A-1", ""])
        self.assertEqual(mons[0].fields["mode"], "2560x1440@144")
        self.assertEqual(mons[1].fields["position"], "2560x0")

    def test_config_values(self):
        values = self.project.config_values()
        self.assertEqual(values["general"]["gaps_in"], 5)
        self.assertEqual(values["decoration"]["blur.enabled"], True)
        self.assertEqual(values["decoration"]["blur.size"], 6)
        self.assertEqual(values["input"]["kb_layout"], "fr")
        self.assertEqual(values["input"]["touchpad.natural_scroll"], True)
        self.assertEqual(values["misc"]["vrr"], 1)

    def test_env_autostart_rules(self):
        self.assertEqual([n for _d, _s, n, _v in self.project.env_vars()],
                         ["XCURSOR_SIZE", "QT_QPA_PLATFORM", "MOZ_ENABLE_WAYLAND"])
        self.assertEqual([c for _d, _s, c in self.project.autostart()],
                         ["noctalia-shell", "uwsm finalize"])
        wr = self.project.rules("window_rule")
        self.assertEqual(wr[0][2]["match"]["class"], "^(pavucontrol)$")
        self.assertTrue(wr[0][2]["float"])
        ws = self.project.rules("workspace_rule")
        self.assertEqual(ws[0][2]["monitor"], "DP-1")  # MONITOR1 resolved

    def test_check_clean(self):
        self.assertEqual(self.project.check(), [])

    def test_requires_recorded(self):
        reqs = [s.name for _d, s in self.project.statements_of("require")]
        self.assertIn("config.binds", reqs)


class TestRoundTrip(ProjectTestCase):
    def test_no_edit_no_diff_no_write(self):
        self.assertEqual(self.project.diff(), "")
        written, backup = self.project.save()
        self.assertEqual(written, [])
        self.assertIsNone(backup)

    def test_edit_one_bind_preserves_everything_else(self):
        before = self.read("config/binds.lua")
        bind = [b for b in self.project.binds() if b.keys == "SUPER + E"][0]
        self.project.edit_bind(bind, "SUPER + E", "exec", "thunar", {},
                               "File manager")
        after_doc = self.project.doc_by_rel("config/binds.lua")
        # untouched lines byte-identical
        for line in before.splitlines():
            if "dolphin" not in line:
                self.assertIn(line, after_doc.text)
        self.assertIn('hl.bind("SUPER + E", hl.dsp.exec_cmd("thunar")',
                      after_doc.text)
        # other files untouched
        self.assertEqual([d.rel for d in self.project.dirty_documents()],
                         ["config/binds.lua"])

    def test_add_and_delete_bind(self):
        self.project.add_bind("SUPER + B", "exec", "firefox", {},
                              "Browser")
        binds = {b.keys: b for b in self.project.binds()}
        self.assertEqual(binds["SUPER + B"].param, "firefox")
        self.assertEqual(binds["SUPER + B"].doc.rel, "config/binds.lua")
        self.project.delete_statement(binds["SUPER + B"].doc,
                                      binds["SUPER + B"].stmt)
        self.assertNotIn("SUPER + B",
                         {b.keys for b in self.project.binds()})
        self.assertNotIn("firefox",
                         self.project.doc_by_rel("config/binds.lua").text)

    def test_monitor_edit_keeps_variable_reference(self):
        mon = self.project.monitors()[0]
        fields = dict(mon.fields)
        fields["position"] = "1920x0"
        fields["mode"] = "1920x1080@60"
        self.project.edit_monitor(mon, fields)
        text = self.project.doc_by_rel("config/monitors.lua").text
        self.assertIn("output = PRIMARY_MONITOR", text)  # not flattened
        self.assertIn('position = "1920x0"', text)
        self.assertIn('mode = "1920x1080@60"', text)
        # second monitor + fallback untouched
        self.assertIn("output = MONITOR2", text)
        self.assertIn('output = ""', text)

    def test_add_monitor(self):
        self.project.add_monitor({"output": "DP-3", "mode": "1920x1080@60",
                                  "position": "4480x0", "scale": 1})
        self.assertIn("DP-3", [m.output for m in self.project.monitors()])

    def test_config_edit_in_place(self):
        self.project.set_config("general", "gaps_in", 8)
        text = self.project.doc_by_rel("config/decorations.lua").text
        self.assertIn("gaps_in = 8", text)
        self.assertIn("gaps_out = 10", text)  # neighbour untouched
        self.assertEqual(self.project.config_values()["general"]["gaps_in"], 8)

    def test_config_nested_edit(self):
        self.project.set_config("decoration", "blur.size", 10)
        self.assertEqual(
            self.project.config_values()["decoration"]["blur.size"], 10)

    def test_config_new_key_appended_to_section_file(self):
        self.project.set_config("input", "kb_options", "caps:escape")
        self.assertEqual(
            self.project.config_values()["input"]["kb_options"], "caps:escape")
        dirty = [d.rel for d in self.project.dirty_documents()]
        self.assertEqual(dirty, ["config/inputs.lua"])

    def test_set_variable(self):
        self.project.set_variable("MONITOR2", "DP-2")
        self.assertEqual(self.project.variables["MONITOR2"], "DP-2")
        self.assertIn('MONITOR2 = "DP-2"',
                      self.project.doc_by_rel("config/variables.lua").text)
        # monitors re-resolve against the new value
        self.assertEqual(self.project.monitors()[1].output, "DP-2")

    def test_env_and_autostart_edits(self):
        self.project.add_env("EDITOR", "nvim")
        self.assertIn("EDITOR", [n for _d, _s, n, _v in self.project.env_vars()])
        self.project.add_autostart("hyprpaper")
        self.assertIn("hyprpaper",
                      [c for _d, _s, c in self.project.autostart()])
        # inserted into the existing hyprland.start block in hyprland.lua
        text = self.project.doc_by_rel("hyprland.lua").text
        self.assertLess(text.index("hyprpaper"), text.index("end)"))

    def test_rule_add_edit(self):
        self.project.add_rule("window_rule",
                              {"match": {"class": "^(mpv)$"}, "float": True})
        rules = self.project.rules("window_rule")
        self.assertEqual(rules[-1][2]["match"]["class"], "^(mpv)$")
        doc, stmt, _f = rules[-1]
        self.project.edit_rule(doc, stmt, "window_rule",
                               {"match": {"class": "^(mpv)$"}, "pin": True})
        self.assertTrue(self.project.rules("window_rule")[-1][2]["pin"])


class TestSaveBackup(ProjectTestCase):
    def test_save_writes_backup_and_atomically(self):
        original = self.read("config/binds.lua")
        self.project.add_bind("SUPER + B", "exec", "firefox")
        diff = self.project.diff()
        self.assertIn("+hl.bind", diff)
        written, backup_dir = self.project.save()
        self.assertEqual(written, ["config/binds.lua"])
        self.assertIsNotNone(backup_dir)
        self.assertEqual((backup_dir / "config" / "binds.lua").read_text(),
                         original)
        self.assertIn("firefox", self.read("config/binds.lua"))
        self.assertEqual(self.project.diff(), "")  # clean after save
        # no temp files left behind
        self.assertEqual(list(self.config.rglob(".hyprutility-*.tmp")), [])

    def test_restore_backup(self):
        self.project.add_bind("SUPER + B", "exec", "firefox")
        _written, backup_dir = self.project.save()
        self.project.restore_backup(backup_dir)
        self.assertNotIn("firefox", self.read("config/binds.lua"))
        self.assertNotIn("SUPER + B", {b.keys for b in self.project.binds()})

    def test_backup_command_covers_all_files(self):
        dest = self.project.backup()
        self.assertTrue((dest / "hyprland.lua").exists())
        self.assertTrue((dest / "config" / "binds.lua").exists())


class TestGeneration(unittest.TestCase):
    def test_bind_lua(self):
        self.assertEqual(
            bind_lua("SUPER + Q", "close", ""),
            'hl.bind("SUPER + Q", hl.dsp.window.close())')
        self.assertEqual(
            bind_lua("SUPER + 2", "move_ws_follow", "2"),
            'hl.bind("SUPER + 2", hl.dsp.window.move({ workspace = 2, follow = true }))')
        self.assertIn("locked = true",
                      bind_lua("XF86AudioMute", "exec", "wpctl mute",
                               {"locked": True}))

    def test_dispatcher_round_trip(self):
        cases = [("exec", "kitty"), ("close", ""), ("float", ""),
                 ("focus_dir", "right"), ("move_dir", "down"),
                 ("focus_ws", "3"), ("move_ws", "special:magic"),
                 ("move_monitor", "DP-1"), ("resize", "40 0"),
                 ("group_toggle", ""), ("exit", "")]
        for action, param in cases:
            lua = dispatcher_lua(action, param)
            got_action, got_param = classify_dispatcher(lua, {})
            self.assertEqual(got_action, action, lua)
            self.assertEqual(got_param, param, lua)

    def test_unknown_dispatcher_is_custom(self):
        action, param = classify_dispatcher(
            'hl.dsp.window.set_prop({ prop = "no_anim", value = "1" })', {})
        self.assertEqual(action, "custom")
        self.assertIn("set_prop", param)


class TestParserEdges(unittest.TestCase):
    def test_comments_and_strings_ignored(self):
        text = ('-- hl.bind("SUPER + X", hl.dsp.exit())\n'
                'local s = "hl.bind(\\"SUPER + Y\\", hl.dsp.exit())"\n'
                'hl.bind("SUPER + Q", hl.dsp.window.close()) -- trailing\n')
        stmts = [s for s in parse_statements(text) if s.kind == "bind"]
        self.assertEqual(len(stmts), 1)

    def test_balanced(self):
        self.assertTrue(balanced_ok('hl.bind("A", hl.dsp.exec_cmd("x{y}"))'))
        self.assertFalse(balanced_ok('hl.bind("A", {'))

    def test_extract_variables_ignores_table_keys(self):
        text = 'hl.config({ general = { gaps_in = 5 } })\nFOO = "bar"\n'
        self.assertEqual(extract_variables(text), {"FOO": "bar"})


class TestCheckWarnings(ProjectTestCase):
    def test_duplicate_bind_and_conf_warning(self):
        self.project.add_bind("SUPER + Q", "exec", "kitty")
        (self.config / "hyprland.conf").write_text("# legacy\n")
        messages = [m for _l, m in self.project.check()]
        self.assertTrue(any("defined 2 times" in m for m in messages))
        self.assertTrue(any("hyprland.conf" in m for m in messages))


class TestThemeTokens(unittest.TestCase):
    def test_dark_and_light_tokens_complete(self):
        from hyprutility import theme
        self.assertEqual(set(theme.TOKENS), {"dark", "light"})
        keys = {"bg", "surface", "surface_2", "border", "text", "muted",
                "accent", "accent_hover", "on_accent", "success",
                "warning", "danger", "selected"}
        for mode, tokens in theme.TOKENS.items():
            self.assertEqual(set(tokens), keys, mode)
            for value in tokens.values():
                self.assertRegex(value, r"^#[0-9A-Fa-f]{6}$")
        self.assertEqual(theme.TOKENS["dark"]["bg"], "#16171B")
        self.assertEqual(theme.TOKENS["dark"]["accent"], "#8B9DFF")
        self.assertEqual(theme.SIDEBAR_WIDTH, 216)
        self.assertIn(theme.detect_mode(), ("dark", "light"))


if __name__ == "__main__":
    unittest.main()
