# Keybinding integrations

These use `voicetty dictate`, which records until you press Enter and prints the text, instead of the
`voicetty` wrapper. The wrapper is simpler; use these if you'd rather not wrap your shell.

## WezTerm (`~/.wezterm.lua`)

```lua
local wezterm = require 'wezterm'
local config = wezterm.config_builder()

config.keys = {
  {
    key = 'v', mods = 'CTRL|SHIFT|ALT',
    action = wezterm.action_callback(function(window, pane)
      window:toast_notification('voicetty', 'Listening… (5 s)', nil, 2000)
      local ok, out = wezterm.run_child_process { 'voicetty', 'dictate', '--seconds', '5' }
      if ok then pane:send_paste((out:gsub('%s+$', ''))) end
    end),
  },
}
return config
```

(`run_child_process` has no terminal attached, hence the fixed `--seconds`.)

## Kitty (`~/.config/kitty/kitty.conf`)

```conf
allow_remote_control yes
map ctrl+shift+alt+v launch --type=overlay sh -c 'kitty @ send-text --match id:$KITTY_PARENT_WINDOW_ID -- "$(voicetty dictate)"'
```

An overlay opens; speak, press Enter, and the text goes to the window underneath.
(Replace `$KITTY_PARENT_WINDOW_ID` with `recent:1` on older kitty versions.)

## tmux (`~/.tmux.conf`)

```tmux
bind-key v display-popup -E "tmux send-keys -t '#{pane_id}' -l \"$(voicetty dictate)\""
```

`prefix v` opens a popup; speak, press Enter, and the text is typed into the pane.
