# rex-quota-sidebar

[![CI](https://github.com/exxmen/rex-quota-sidebar/actions/workflows/ci.yml/badge.svg)](https://github.com/exxmen/rex-quota-sidebar/actions/workflows/ci.yml)

A compact, toggleable right-side AI quota sidebar for the [Rex](https://www.superlogical.com/rex) terminal multiplexer, powered by [CodexBar](https://github.com/steipete/CodexBar).

<p><img src="assets/sidebar.png" alt="rex-quota-sidebar preview" width="220" /></p>

## Features

- **Visible by default on new tabs (`Cmd+T`):** Opens every new tab with a narrow right-side split (default `14%` width). *(Tabs opened via Rex's GUI `+` button start as a plain tab; press `Cmd+Shift+U` to toggle the sidebar on.)*
- **Toggleable anytime (`Cmd+Shift+U`):** Closes or re-opens the sidebar without stealing focus, and automatically snaps back to your configured `ratio` on reopen.
- **Smart `Cmd+W` close:** Closing the last non-sidebar pane in a tab closes the whole tab instead of leaving the sidebar expanded alone.
- **Auto-resume on restart:** Registers a Rex Program Resume rule so restored sidebars restart automatically after a reboot or Rex Server restart instead of dropping to a plain shell prompt.
- **Compact & glare-free:** Bold provider names and color-coded remaining percentages (green ≥ 50%, yellow 20–49%, red < 20%), pace delta, and local reset time (`HH:MM` within 24h, `Mon D` beyond 24h).
- **Inline logos:** Renders 64×64 PNG logos via the Kitty graphics protocol (auto-extracted from `CodexBar.app` on macOS into `~/.config/rex/logos/`), with colored Unicode glyph fallback (`logos = false` or non-macOS).
- **Clean output:** Hides errored providers, skips unlimited windows, and hides the terminal cursor so clicking the sidebar won't blink.
- **Remote host support:** Works in SSH/Tailscale remote Rex sessions with zero remote setup—streams rendered frames from your local Mac into the remote pane.
- **Shared cross-tab cache:** Open sidebars share a per-user cache file (45s TTL by default) so new tabs render instantly and multiple tabs don't duplicate `codexbar` calls.
- **Custom ordering & filtering:** Pin specific providers to the top (`order`) or hide providers (`hide`) without changing your CodexBar settings.
- **Lightweight:** Pure Python 3 stdlib + Lua (no `pip` packages or Node runtime; only requires the `codexbar` CLI).

## Prerequisites

- [Rex](https://www.superlogical.com/rex)
- `codexbar` CLI (no need to keep the menu bar app running):
  ```bash
  brew install --cask codexbar
  ```
- Python 3.9+

## Install

1. Clone into `~/.config/rex/rex-quota-sidebar`:
   ```bash
   git clone https://github.com/exxmen/rex-quota-sidebar.git ~/.config/rex/rex-quota-sidebar
   ```
2. Add to `~/.config/rex/init.lua`:
   ```lua
   require("rex-quota-sidebar").setup({
       key = "shift+cmd+u",
       default_on_new_tab = true,
       ratio = 0.86,
       interval = 60,
       logos = true,
       smart_close = true,
   })
   ```
3. Validate and reload Rex:
   ```bash
   rex config check && rex config reload
   ```

## Update

```bash
git -C ~/.config/rex/rex-quota-sidebar pull && rex config reload
```

## Testing

CI runs on [InstaBox](https://instabox.sh) runners (`instabox-medium`) for pushes to `main`, pull requests, and manual dispatch. Locally:

```bash
python3 -m unittest discover -s tests -v
luac -p init.lua && lua tests/test_init.lua
```

## Options

| Option | Default | Description |
| --- | --- | --- |
| `key` | `"shift+cmd+u"` | Keybinding to toggle the sidebar (`false` to disable binding). |
| `default_on_new_tab` | `true` | Bind `cmd+t` to open new tabs with the sidebar visible. |
| `ratio` | `0.86` | Main pane fraction (`0.86` = 86% main, 14% sidebar). |
| `interval` | `60` | Refresh interval in seconds. |
| `label` | `"quota-sidebar"` | Rex block label used to identify and toggle the sidebar. |
| `logos` | `true` | Render inline Kitty PNG logos (`false` uses colored glyphs). |
| `smart_close` | `true` | Bind `cmd+w` to close the whole tab when closing the last non-sidebar pane. |
| `resume` | `true` | Register a Rex Program Resume rule so the sidebar restarts automatically after a reboot or server restart. |
| `cache_ttl` | `45` | Shared per-user cache TTL in seconds (`0` disables caching). Used for the instant first paint; periodic refreshes always fetch fresh data (deduplicating fetches started within 5s). |
| `order` | `nil` | Optional list of provider IDs to pin first (e.g. `{ "cursor", "opencodego" }`). |
| `hide` | `nil` | Optional list of provider IDs to hide (e.g. `{ "minimax" }`). |

## License

[MIT](LICENSE)
