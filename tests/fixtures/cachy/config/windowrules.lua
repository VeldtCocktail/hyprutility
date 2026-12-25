hl.window_rule({
    match = { class = "^(pavucontrol)$" },
    float = true,
    center = true,
})
hl.window_rule({ name = "steam-game", match = { class = "^(steam_app_.*)$" }, workspace = "9", fullscreen = true })
