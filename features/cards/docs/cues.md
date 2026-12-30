# Cues

## `cards.pack_opened`

Shown when a pack is opened: a header ("Alice opened the Starter Pack!") and all cards at once in a grid of up to three per row, each flipping in one after another with a frame and glow in its rarity's color. The cards are drawn in the [card face](player-page.md#card-face) variant `card_variant` (compact by default). If the pack has more than `cards_per_page` cards, the grid shows them in pages, each for `page_ms`.

| Config (`[cues.pack_opened]`) | Default |
|-------------------------------|---------|
| `template` | `"cues/pack_opened.html"` |
| `duration_ms` | `6000`, but replaced when the cue is played: `page_ms` × number of pages |

Template data:

| Placeholder | Value |
|-------------|-------|
| `{{ viewer }}` | The viewer's display name |
| `{{ pack }}` | The pack's `name` |
| `{{ pack_image }}` | The pack's `image`, or `images.pack`. Use it as `{{ $assets }}/{{ pack_image }}` |
| `{{ count }}` | Number of cards |
| `{{ page_ms }}`, `{{ page_count }}` | Page timing; the template uses them for its CSS animation delays |
| `{{ variant }}` | `reveal.card_variant` (`compact` or `detailed`); the template includes `cues/card-{variant}.html` per card and sizes its grid by it |
| `{{#each pages}}` | One entry per page, with `{{#each cards}}` inside: per card `{{ name }}`, `{{ kind }}` (the key, e.g. `weapon`), `{{ kind_name }}` (from `texts.kinds`), `{{ rarity }}` (its name), `{{ color }}`, `{{ image }}`, `{{ description }}`, `{{ size }}` (empty for characters), `{{ action }}` (of an action card, weapons too: object with `cycle_time` and `conditions`, a list of texts; or null), `{{ weapon }}` (object with `weapon_type`, `fire_mode`, `damage`, `accuracy`, `reload_time`, `max_loaded_ammo`, `crit_multiplier`, or null) and `{{ character }}` (object with `stats`: `max_health`, `accuracy`, `crit_chance`, `action_rate`, and `slots`: list of `name`, `amount`; or null) and `{{ passive }}` (object with `name` and `description`, or null) |
| `{{ $assets }}` | Asset folder URL |

The cue is markup in [`assets/cues/pack_opened.html`](../src/tg_feature_cards/assets/cues/pack_opened.html) and look and animation in [`pack_opened-style.html`](../src/tg_feature_cards/assets/cues/pack_opened-style.html) (included by it; no placeholders, the timing arrives as CSS variables on the root element). To customize either, copy it to `assets/cards/cues/` in the project folder and edit the copy; see [Overlay → Overriding assets](../../../docs/guide/overlay.md#overriding-assets). The [card face](player-page.md#card-face) itself lives in [`assets/cues/card-compact.html`](../src/tg_feature_cards/assets/cues/card-compact.html) and [`card-detailed.html`](../src/tg_feature_cards/assets/cues/card-detailed.html), its look in [`card-style.html`](../src/tg_feature_cards/assets/cues/card-style.html) and the parts per kind in [`card-compact/`](../src/tg_feature_cards/assets/cues/card-compact/) and [`card-details/`](../src/tg_feature_cards/assets/cues/card-details/) (all included by the cue); each can be overridden the same way. The default images can be replaced the same way, e.g. `assets/cards/images/weapon.svg`.

Fights are not cues: they are on the [combat overlay](combat-overlay.md).
