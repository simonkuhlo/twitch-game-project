# Looter

Viewers open chests, find random items and collect them in an inventory. Low on-screen noise: a short cue only when someone opens a chest. There is no currency.

| | |
|---|---|
| Feature key | `looter` |
| Package | `tg_feature_looter` |
| Config file | `config/features/looter.toml` (overrides [`defaults.toml`](src/tg_feature_looter/defaults.toml)) |
| Data | `data/looter.sqlite3`: who owns which items (see [Data](#data)) |

## Actions

Both are only available while the active scenario includes them. The shipped `config/scenarios.toml` offers `looter.*` in the `lobby` scenario.

### `looter.open_chest`

The viewer opens a chest:

1. An item is rolled from the [item pool](#item-pool).
2. It is added to the viewer's inventory.
3. The [`item_found`](#looteritem_found) cue is shown in the overlay.
4. If the chest was opened with a channel point redemption, the redemption is marked fulfilled. If the item couldn't be stored (e.g. the database file isn't writable), the redemption is canceled instead, which refunds the points, and no cue is shown.

Default trigger: channel point reward **"Open chest"** for **500** points, with the prompt "Open a chest and find a random item!". The reward exists on Twitch while a scenario offering this action is active; see [Twitch](../../docs/guide/twitch.md).

Dev console: `open_chest Alice`.

### `looter.show_inventory`

The bot replies in chat, as a reply to the viewer's message, with everything the viewer has found:

```
Alice's inventory: Crown of Ages, Dragon Scale, 2x Healing Potion, 3x Rusty Dagger, Stale Bread
```

Items are listed rarest first, then by name. Several copies of an item are shown once, with a count. Items that were removed from the pool are listed last under their `id`. If the list doesn't fit into one chat message (500 characters), the last items are replaced by "and N more". All texts are [configurable](#settings).

Default trigger: chat command **`!inventory`**.

Dev console: `show_inventory Alice`. The reply is printed as `[chat] ...`.

## Item pool

A chest roll has two steps:

1. **Pick a rarity**, weighted by the rarities' `weight`. The shipped weights add up to 100, so they read as percentages: Common 60 %, Uncommon 25 %, Rare 10 %, Epic 4 %, Legendary 1 %.
2. **Pick an item of that rarity**, weighted by the items' `weight` (default `1`: all items of a rarity are equally likely).

Example: with two Rare items of weight 1 and 3, a chest contains the first one with 10 % × 1/4 = 2.5 %.

Shipped pool:

| Rarity | Items |
|--------|-------|
| Common (60) | Rusty Dagger, Wooden Shield, Stale Bread |
| Uncommon (25) | Healing Potion, Silver Ring |
| Rare (10) | Enchanted Bow, Mage Robe |
| Epic (4) | Dragon Scale, Phoenix Feather |
| Legendary (1) | Crown of Ages |

## Settings

`[settings]` in `config/features/looter.toml`:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `rarities` | table of rarities | see above | One `[settings.rarities.<key>]` table per rarity, **from most common to rarest**. This order decides the inventory order. Tables merge with the defaults key by key |
| `items` | list of items, at least 1 | see above | One `[[settings.items]]` entry per item. Your list **replaces** the default list as a whole |
| `default_image` | path | `"images/chest.svg"` | Overlay image for items without their own `image`, relative to the feature's assets folder |
| `inventory` | table | see below | Texts of the `!inventory` reply |

A rarity, `[settings.rarities.<key>]`:

| Key | Type | Meaning |
|-----|------|---------|
| `name` | text | Shown to viewers, e.g. `"Legendary"` |
| `weight` | number ≥ 0 | Relative chance of this rarity. `0` switches the rarity off |
| `color` | `"#RRGGBB"` | Text color of the item in the overlay cue |

An item, `[[settings.items]]`:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `id` | text: lowercase letters, digits, `_` | required | Stable key stored in inventories. Keep it when renaming the item, or viewers lose it |
| `name` | text, 1–60 characters | required | Shown to viewers |
| `rarity` | rarity key | required | Must be one of the `rarities` |
| `weight` | number > 0 | `1` | Relative chance within its rarity |
| `image` | path, or omit | `default_image` | Overlay image, relative to the feature's assets folder. Put new images in `assets/looter/` in the project folder, e.g. `image = "images/crown.png"` → `assets/looter/images/crown.png` |

Startup fails with a clear message if an item names an unknown rarity, two items share an `id`, or a rarity with a weight above 0 has no items.

Texts of the `!inventory` reply, `[settings.inventory]`. `{placeholders}` are filled in; an unknown placeholder fails at startup.

| Key | Default | Placeholders |
|-----|---------|--------------|
| `reply` | `"{viewer}'s inventory: {items}"` | `{viewer}`, `{items}` (the joined list) |
| `empty` | `"{viewer} hasn't found anything yet. Open a chest!"` | `{viewer}` |
| `item` | `"{name}"` | `{name}`, `{count}`, `{rarity}` |
| `stacked_item` | `"{count}x {name}"` | Used instead of `item` when the viewer has more than one: `{name}`, `{count}`, `{rarity}` |
| `separator` | `", "` | Between items |
| `more` | `" and {count} more"` | Appended when the list had to be shortened: `{count}` |

## Cues

### `looter.item_found`

Shown when a chest is opened. It slides in from below, the image shakes, and it fades out after 5 seconds. The item is shown in its rarity's color, with the rarity's name.

| Config (`[cues.item_found]`) | Default |
|------------------------------|---------|
| `template` | `"cues/item_found.html"` |
| `duration_ms` | `5000`. The template's fade-out starts at 4600 ms, so change both together |

Template data:

| Placeholder | Value |
|-------------|-------|
| `{{ viewer }}` | The viewer's display name |
| `{{ item }}` | The item's `name` |
| `{{ rarity }}` | The rarity's `name` |
| `{{ color }}` | The rarity's `color` |
| `{{ image }}` | The item's `image`, or `default_image`. Use it as `{{ $assets }}/{{ image }}` |
| `{{ $assets }}` | Asset folder URL |

To customize it, copy [`assets/cues/item_found.html`](src/tg_feature_looter/assets/cues/item_found.html) to `assets/looter/cues/item_found.html` in the project folder and edit the copy; see [Overlay → Overriding assets](../../docs/guide/overlay.md#overriding-assets). The chest image can be replaced the same way via `assets/looter/images/chest.svg`.

## Data

Inventories are stored in `data/looter.sqlite3` (the folder is `storage.data_dir` in [`app.toml`](../../docs/guide/configuration.md#apptoml)). Tables: `viewers` (Twitch user id, login, display name) and `inventory` (viewer id, item `id`, count). Delete the file to reset all inventories. Stop the system first.

## Example configuration

```toml
[settings.rarities.legendary]
weight = 0.5  # twice as rare as shipped

[settings.inventory]
reply = "🎒 {viewer}: {items}"

[actions.open_chest]
triggers = [
  { kind = "channel_points", title = "Open a chest", cost = 250, cooldown_seconds = 10 },
]

[actions.show_inventory]
triggers = [{ kind = "chat_command", command = "bag" }]
```

To add, remove or rename items, edit the `[[settings.items]]` list in `config/features/looter.toml`; the shipped file contains the whole pool. Because the list replaces the default list as a whole, it must always contain every item you want, and every rarity with a weight above 0 needs at least one item. Run `uv run tgame check` after editing.
