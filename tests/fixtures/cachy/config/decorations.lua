hl.config({
    general = {
        gaps_in = 5,
        gaps_out = 10,
        border_size = 2,
        layout = "dwindle",
        resize_on_border = true,
    },
    decoration = {
        rounding = 10,
        active_opacity = 1.0,
        inactive_opacity = 0.95,
        blur = {
            enabled = true,
            size = 6,
            passes = 2,
        },
        shadow = {
            enabled = true,
            range = 4,
        },
    },
    misc = {
        disable_hyprland_logo = true,
        vrr = 1,
    },
    animations = {
        enabled = true,
    },
})
