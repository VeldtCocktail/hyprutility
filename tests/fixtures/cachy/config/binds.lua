local mod = "SUPER"

-- Apps
hl.bind(mod .. " + Return", hl.dsp.exec_cmd(TERMINAL), { description = "Terminal" })
hl.bind("SUPER + E", hl.dsp.exec_cmd("dolphin"), { description = "File manager" })
hl.bind("SUPER + Z", hl.dsp.exec_cmd("noctalia-shell ipc call settings toggle"), { description = "Noctalia settings" })
hl.bind("SUPER + Space", hl.dsp.exec_cmd("noctalia-shell ipc call launcher toggle"), { description = "Launcher" })

-- Windows
hl.bind("SUPER + Q", hl.dsp.window.close(), { description = "Close window" })
hl.bind("SUPER + V", hl.dsp.window.float(), { description = "Toggle floating" })
hl.bind("SUPER + F", hl.dsp.window.fullscreen())
hl.bind("SUPER + left", hl.dsp.focus({ direction = "left" }))
hl.bind("SUPER + SHIFT + left", hl.dsp.window.move({ direction = "left" }))
hl.bind("SUPER + mouse:272", hl.dsp.window.drag(), { mouse = true })
hl.bind("SUPER + mouse:273", hl.dsp.window.resize(), { mouse = true })

-- Workspaces
hl.bind("SUPER + 1", hl.dsp.focus({ workspace = 1 }))
hl.bind("SUPER + SHIFT + 1", hl.dsp.window.move({ workspace = 1 }))
hl.bind("SUPER + S", hl.dsp.workspace.toggle_special("magic"))

-- Media (locked + repeating)
hl.bind("XF86AudioRaiseVolume", hl.dsp.exec_cmd("wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%+"), { locked = true, repeating = true })
hl.bind("XF86AudioMute", hl.dsp.exec_cmd("wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle"), { locked = true })

-- Custom lua function bind (must stay read-only / untouched)
hl.bind("SUPER + Tab", function()
    hl.dispatch(hl.dsp.window.cycle_next())
    hl.dispatch(hl.dsp.window.alter_zorder({ mode = "top" }))
end)
