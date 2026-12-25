-- See https://wiki.hypr.land/configuring/core/monitors/
hl.monitor({
    output = PRIMARY_MONITOR,
    mode = "2560x1440@144",
    position = "0x0",
    scale = 1,
})

hl.monitor({
    output = MONITOR2,
    mode = "1920x1080@60",
    position = "2560x0",
    scale = 1,
    transform = 0,
})

-- fallback for unknown displays
hl.monitor({ output = "", mode = "preferred", position = "auto", scale = 1 })
