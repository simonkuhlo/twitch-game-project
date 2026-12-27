# Player page

The feature adds **Trading card game** (title: `page_title`) to the [player page](../../../docs/guide/player-page.md), at `/f/cards/`, with a tab per topic: `/f/cards/loadout/<character>` (the characters the viewer may play and their loadouts), `/f/cards/inventory` (their cards, characters included, and how many are missing) and `/f/cards/duels` (stats and the latest `duels.page_history` duels). See the [guide](../../../docs/guide/player-page.md#what-viewers-see) for what viewers see.

Saving a loadout replaces the character's whole loadout. The server checks it against the same rules as everywhere: the player may play the character, each slot group exists and accepts the kinds put into it (never characters), none of the cards is a [trophy](collections.md#restricted-cards), the cards' sizes fit its `amount`, and no card is equipped more often than the player owns it (counted per character: only the active one fights). A loadout that breaks a rule is refused with every reason, and nothing is saved.

API, under `/f/cards/api/` (needs a login; changes need the `X-Tgame` header):

| Route | Body | Answer |
|-------|------|--------|
| `GET /player` | | Everything the page shows: `rarities` (most common first), `cards` the player owns (rarest first, with image URL, kind name, `equipable` (`false` for trophies too), `restriction` (the label of a [restricted card](collections.md#restricted-cards), or `null`), `size` (`null` for characters) `action` (of an [action card](combat.md#action-cards): `cycle_time` and `conditions`, texts saying when it can be used), `weapon` (stats, weapon type and fire mode) and `character` (`stats` and `slots` of a character card); what the card isn't is `null`), `passive` (`name`, `description`, or `null`), `owned` (card id → copies), `missing` (the enabled collections' cards the player doesn't own but could get, as groups of `kind`, `kind_name`, `rarity` and `count`: which cards they are is never sent), `characters` the player may play (stats, slot groups and `passive`), `active_character`, `loadouts` (per playable character: slot group id → card ids, as the current rules allow), `duels` (`stats`: `wins`, `losses`, `draws`; `history`: the latest duels, latest first, each with `id`, `fought_at`, `character`, `opponent`, `opponent_character`, `result` `win`/`loss`/`draw`, `duration`) |
| `PUT /character` | `{"character": "<id>"}` | The new player data; `422` for an unknown character or one the player doesn't own |
| `PUT /loadout/<character>` | `{"slots": {"<group>": ["<card id>", ...]}}` | The new player data; `422` with `{"detail": ["<problem>", ...]}` (also for a character the player doesn't own); `404` for an unknown character |

Every edit of a loadout stays on the page until *Save*, so a duel never uses a half-finished one.

Code: `player_api.py` (routes), `domain/characters.py` (`loadout_problems`), and in `pages/`:

| File | Contents |
|------|----------|
| `index.html`, `app.js`, `cards.css` | The page and its tabs |
| `tabs/loadout.js` | Loadout tab: the slots, and the picker for the selected row |
| `slots.js`, `slots.css` | The slots of a loadout and the picker, shared with the fighters of [Balancing](admin-area.md#balancing) and [Simulators](admin-area.md#simulators) (`contenders.js`) |
| `tabs/inventory.js`, `tabs/duels.js` | The other tabs |
| `tabs/filters.js` | Search, filters and sorting, shared by the picker and the inventory |
| `tabs/details.js` | One card in full, in a dialog |
| `loadout.js` | Edits as pure functions: the rules the page checks before the server does, and why a card doesn't fit (`placement`) |
| `drag.js` | Drag and drop on Pointer Events, for mouse and touch |
| `card.js`, `card.css` | The [card face](#card-face) and the look of the slots, shared with the admin area |

## Loadouts and auto-equip

A slot group holds cards up to its `amount`: every equipped card takes up its `size`. A group accepts the card kinds listed in its `kinds` (empty: any equipable kind). Characters and bosses never go into slots.

With `auto_equip = true`, each new equipable card (but no [trophy](collections.md#restricted-cards)) goes into the **first** slot group (in the character's order) that accepts its kind and still has room. If none has room, the card only goes to the inventory. A card is equipped at most as often as the player owns it.

Loadouts are stored by card and slot group `id`. If the config changes (a card or group removed, a group made smaller, a card [restricted](collections.md#restricted-cards)), the parts of a loadout that no longer fit are ignored, not deleted: undoing the change brings them back.

## Card face

Every card is drawn the same way, on the player page (`pages/card.js`, `pages/card.css`) and in the overlay (`assets/cues/card-detailed.html` with `card-details/`, `card-compact.html` with `card-compact/`, the look of both in `card-style.html`), in one of two variants. Both have a border in the rarity's color; sizes are the same for every kind. Everything else (panel, text, fonts) comes from the shared theme (`--tg-*` variables, see [Overlay → Theme](../../../docs/guide/overlay.md#theme)), on the player page through `player.css`, so both places look alike.

| Variant | Rows, top to bottom | Used by |
|---------|---------------------|---------|
| **detailed** | Header (name, taking the free space; slot `size` on the right, none for characters), image, info bar (kind and rarity), details | The details of a card on the player page; overlay pack opening with `reveal.card_variant = "detailed"` |
| **compact** | Image, name; in the overlay also one short line by kind | Player page inventory, picker, loadout slots and the card being dragged (a fixed size by default; the page stretches it over every slot a card of size 2+ covers); overlay pack opening (the default, easier to read on stream than the detailed card) |

On the player page the details have **pages** with tabs directly below the info bar, in this order: *Stats*, *Use* (when an action card can be used), *Passive*, *Info* (the description). For action cards that are no weapon, *Info* comes first: it says what they do. A card only has the pages it has something for; the tabs also show if that is just one, so all cards look alike. A long text scrolls. The overlay's detailed card has no pages, since nobody can click there: it shows the stats with the passive below, and no description for weapons and characters.

A [restricted card](collections.md#restricted-cards) has a label on its image on the player page and in the admin area (*Trophy*).

The details depend on the kind:

| Kind | Details |
|------|---------|
| `weapon` | Table: weapon type, fire mode, damage, accuracy, cycle time, reload time, ammo, crit multiplier; the [passive](combat.md#passives)'s name and description, if it has one; on the player page also the description. Its [conditions](combat.md#action-cards), if it has some |
| `action` | The description, the cycle time and the [conditions](combat.md#action-cards); the passive, if it has one |
| `passive`, `consumable` | The description |
| `character`, `boss` | Two tables: stats (health, accuracy, crit chance, action rate) on the left, slot groups and their amounts on the right; the passive, if it has one; on the player page also the description |

The overlay's compact card has one line under the name, in the theme's accent colour, also by kind:

| Kind | Line |
|------|------|
| `weapon` | Damage and weapon type (*12 dmg · revolver*) |
| `action`, `passive`, `consumable` | The kind's name (`texts.kinds`) |
| `character`, `boss` | Health (*100 HP*) |

The card only draws the card: counts (*×2*, *1 of 2 free*), buttons and drag and drop belong to the page around it. To change a kind's details: on the player page its entry in `PAGES` (`card.js`), in the overlay `assets/cues/card-details/<kind>.html` (shared parts: `passivePages` and `Conditions` in `card.js`, `card-passive.html` and `card-conditions.html` next to `card-details/`; the compact line: `assets/cues/card-compact/<kind>.html`). Sizes: `--card-detailed-w/-h` and `--card-compact-w/-h` in `card.css`, `--cards-detailed-w/-h` and `--cards-compact-w/-h` in `card-style.html`.
