# Looter

Viewers open chests and find items. Low on-screen noise: a short cue only when someone opens a chest.

| | |
|---|---|
| Feature key | `looter` |
| Package | `tg_feature_looter` |
| Config file | `config/features/looter.toml` (overrides [`defaults.toml`](src/tg_feature_looter/defaults.toml)) |
| Status | M1 skeleton: every chest contains the same placeholder item. Item pool, inventory and `!inventory` come in milestone 4 |

## Actions

### `looter.open_chest`

The viewer opens a chest:

1. The viewer finds the item set in `placeholder_item`.
2. The [`item_found`](#looteritem_found) cue is shown in the overlay.
3. If the chest was opened with a channel point redemption, the redemption is marked fulfilled.

Default trigger: channel point reward **"Open chest"** for **500** points, with the prompt "Open a chest and find a random item!". The reward exists on Twitch while a scenario offering this action is active; see [Twitch](../../docs/guide/twitch.md).

Only available while the active scenario includes it. The shipped `config/scenarios.toml` offers `looter.*` in the `lobby` scenario. Try it in the dev console: `scene Lobby`, then `open_chest Alice`.

## Settings

`[settings]` in `config/features/looter.toml`:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `placeholder_item` | text | `"Mysterious Pebble"` | The item every chest contains, until the item pool exists |

## Cues

### `looter.item_found`

Shown when a chest is opened. It slides in from below, the chest shakes, and it fades out after 5 seconds.

| Config (`[cues.item_found]`) | Default |
|------------------------------|---------|
| `template` | `"cues/item_found.html"` |
| `duration_ms` | `5000`. The template's fade-out starts at 4600 ms, so change both together |

Template data:

| Placeholder | Value |
|-------------|-------|
| `{{ viewer }}` | The viewer's display name |
| `{{ item }}` | The item found |
| `{{ $assets }}` | Asset folder URL. The default template uses `{{ $assets }}/images/chest.svg` |

To customize it, copy [`assets/cues/item_found.html`](src/tg_feature_looter/assets/cues/item_found.html) to `assets/looter/cues/item_found.html` in the project folder and edit the copy; see [Overlay → Overriding assets](../../docs/guide/overlay.md#overriding-assets). The chest image can be replaced the same way via `assets/looter/images/chest.svg`.

## Example configuration

```toml
[settings]
placeholder_item = "Golden Spoon"

[actions.open_chest]
triggers = [
  { kind = "channel_points", title = "Open a chest", cost = 250, cooldown_seconds = 10 },
]

[cues.item_found]
duration_ms = 5000
```
