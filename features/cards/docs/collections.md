# Collections

A collection is a folder in `data/cards/collections/` (`data` is `storage.data_dir` in [`app.toml`](../../../docs/guide/configuration.md#apptoml)). Its name is the collection's **id** (lowercase letters, digits, `_`):

```
data/cards/collections/western/
  collection.toml      credits, rarities, types, cards, packs
  images/colt.png      any images, named by the cards and packs
```

The [Card catalog page](admin-area.md#card-catalog-editor) creates and edits it; you can also write it by hand. `data/` is not in git: **keep a copy of the folder**.

- **Enabled** collections are listed in the setting `collections`; the Card catalog page has a button for it. Others are ignored. Changes to a collection apply after a system restart.
- **Ids are prefixed.** Inside a collection, cards and packs have short ids (`colt`). Everywhere else (settings, trigger args, the dev console, players' inventories) they are `<collection>/<id>`, e.g. `western/colt`, so two collections can both have a `colt`. Renaming the folder therefore orphans the copies players own.
- **Rarities and types are shared.** Two collections with the rarity `rare` mean the same one; name and color of the collection listed first in `collections` count. The order is merged: `common, rare` and `common, uncommon, rare` give `common, uncommon, rare`.
- **A missing or disabled collection is only a warning.** Whatever refers to it (default character, starter cards, a pack's reward) is ignored; redeeming such a pack is refunded. Players keep their copies, unused, until it is back. An unknown id in a collection that *is* enabled is an error, as is an invalid `collection.toml`: `tgame check` names the file and the key.

`collection.toml`:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `name` | text, 1–60 characters | required | Shown on the Card catalog page |
| `author`, `license`, `description`, `version` | text | `""` | Credits: who made the cards and the art, what others may do with it, what it is, which version |
| `rarities` | table of rarities | `{}` | One `[rarities.<key>]` table per rarity, **from most common to rarest** |
| `weapon_types` | list of text | `[]` | Allowed `weapon_type` values of weapon cards |
| `fire_modes` | list of text | `[]` | Allowed `fire_mode` values of weapon cards |
| `cards` | list of cards | `[]` | One `[[cards]]` entry per card, characters included |
| `packs` | list of packs | `[]` | One `[[packs]]` entry per pack |

A small, complete one:

```toml
name = "Western"
author = "Ann"
license = "CC BY 4.0"
weapon_types = ["revolver"]
fire_modes = ["single"]

[rarities.common]
name = "Common"
color = "#B8B8B8"

[[cards]]
id = "drifter"
name = "Drifter"
kind = "character"
rarity = "common"
stats = { max_health = 100, accuracy = 80, crit_chance = 10, action_rate = 1.0 }
slots = [{ id = "weapons", name = "Weapons", amount = 2, kinds = ["weapon"] }]

[[cards]]
id = "colt"
name = "Colt"
kind = "weapon"
rarity = "common"
image = "images/colt.png"
weapon_type = "revolver"
fire_mode = "single"
damage = 30
accuracy = 70
cycle_time = 0.5
reload_time = 3
max_loaded_ammo = 6
crit_multiplier = 2

[[packs]]
id = "starter"
name = "Starter Pack"
amounts = { 1 = 70, 2 = 30 }
rarities = { common = 1 }
```

## Cards, packs and rarities

A rarity, `[rarities.<key>]`:

| Key | Type | Meaning |
|-----|------|---------|
| `name` | text | Shown to viewers, e.g. `"Epic"` |
| `color` | `"#RRGGBB"` | Frame color of the card in the overlay |
| `availability` | `"normal"` (default), `"trophy"` or `"unobtainable"` | What players can do with its cards, see [Restricted cards](#restricted-cards) |

How often a rarity drops is set per pack, not here.

A card, `[[cards]]`. All cards:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `id` | text: lowercase letters, digits, `_` | required | Stable key stored in inventories and loadouts. Keep it when renaming the card, or players lose it |
| `name` | text, 1–60 characters | required | Shown to viewers |
| `kind` | `"weapon"`, `"action"`, `"passive"`, `"consumable"`, `"character"` or `"boss"` | required | Decides the other fields and how the game uses the card |
| `rarity` | rarity key | required | Must be one of the `rarities` |
| `weight` | number > 0 | `1` | Relative chance among the cards of the same rarity in a pack |
| `availability` | `"normal"`, `"trophy"` or `"unobtainable"`, or omit | what its rarity says | What players can do with this card, see [Restricted cards](#restricted-cards) |
| `description` | text | `""` | Shown on the card in the overlay, e.g. what a passive does |
| `image` | path, or omit | per kind, see `images` | Image, relative to the collection's folder, e.g. `"images/colt.png"`; it can't be outside of it. A character's image is also shown in fights |

Equipable cards (all but characters and bosses) also have:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `size` | number ≥ 1 | `1` | Slot capacity it takes up when equipped |

Action cards (`kind = "weapon"` or `"action"`) also have, see [Action cards](combat.md#action-cards):

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `cycle_time` | seconds ≥ 0 | required | Time after a use before the card is ready again |
| `initial_cooldown` | seconds ≥ 0 | `0` | Time after the character entered the fight before the card is ready for the first time |
| `health_below` | percent (above 0, up to 100), or omit | not set | Only ready while the character's health is below this percentage of their max health |
| `max_uses` | number ≥ 1, or omit | not set | At most this many uses per fight, counted for each equipped copy |
| `passive` | table, or omit | not set | What the card does by itself, see below |
| `held_image` | path, or omit | weapons: by type, see [`sprites`](settings.md); others: the card's `image` | What a fighter holds when they use the card, see [Sprites](#sprites) |

Action cards that are no weapon (`kind = "action"`) also have `effects` (list of [effects](combat.md#rules), at least 1): what happens when the card is used.

Weapon cards (`kind = "weapon"`) also have, all required:

| Key | Type | Meaning |
|-----|------|---------|
| `weapon_type` | one of `weapon_types` | Other cards' effects can refer to it |
| `fire_mode` | one of `fire_modes` | Other cards' effects can refer to it |
| `damage` | number ≥ 0 | Base damage of a hit |
| `accuracy` | 0–100 | In percent; part of the hit chance |
| `reload_time` | seconds ≥ 0 | Time to reload when the loaded ammo is used up |
| `max_loaded_ammo` | number ≥ 0 | Shots per reload; `0` never reloads (e.g. melee) |
| `crit_multiplier` | number ≥ 1 | Damage multiplier of a critical hit |

Passive cards (`kind = "passive"` or `"consumable"`) also have `rules` (list, default `[]`): what they do in combat, see [Rules](combat.md#rules). A card without rules does nothing.

Character cards (`kind = "character"`) and boss cards (`kind = "boss"`) have no `size` and also have, both required:

| Key | Type | Meaning |
|-----|------|---------|
| `stats` | table | `max_health` (> 0), `accuracy` (0–100), `crit_chance` (0–100), `action_rate` (seconds between actions, > 0), `threat` (≥ 0, optional, default `1`: how likely enemies attack this character, see [Targets](combat.md#targets)) |
| `slots` | list of slot groups, at least 1 | In order: auto-equip fills the first group with room |

and optionally a `passive`, a `sprite` (see [Sprites](#sprites)) and `targeting`, whom the character prefers to attack (see [Targets](combat.md#targets)):

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `prefer` | a [preference](combat.md#targets) | `"none"` | Which enemies it prefers |
| `strength` | number ≥ 1 | `5` | The threat of preferred enemies is multiplied by this |

A `passive` (action cards, characters and bosses, see [Passives](combat.md#passives)):

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `name` | text | required | Shown on the card, and in the duel replay when it fires |
| `description` | text | `""` | Shown on the card: what it does |
| `rules` | list of rules, at least 1 | required | When it fires and what it does, see [Rules](combat.md#rules) |

Their `id` is also stored with players (the chosen character) and loadouts.

```toml
[[cards]]
id = "gunslinger"
name = "Gunslinger"
kind = "character"
rarity = "common"
stats = { max_health = 100, accuracy = 80, crit_chance = 10, action_rate = 1.0 }
slots = [
  { id = "actions", name = "Actions", amount = 3, kinds = ["weapon", "action"] },
  { id = "universal", name = "Universal", amount = 1 },
]
```

A slot group, an entry of `slots`: `id` (stable key), `name` (shown to viewers), `amount` (capacity, ≥ 1) and `kinds` (list of equipable kinds it accepts: `weapon`, `action`, `passive`, `consumable`; empty or omitted: any of them). Only the kinds named are accepted: a group for `weapon` takes no other action cards, and one for `action` no weapons.

A pack, `[[packs]]`:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `id` | text: lowercase letters, digits, `_` | required | With the collection's id in front, named by the `args.pack` of an `open_pack` trigger |
| `name` | text | required | Shown to viewers |
| `amounts` | table: card count → weight | required | E.g. `{ 1 = 69, 2 = 29, 3 = 2 }`. Counts ≥ 1, at least one weight above 0 |
| `rarities` | table: rarity → weight | required | E.g. `{ common = 70, rare = 30 }`. Rarities left out never drop |
| `cards` | list of card ids | `[]` | Whitelist: these cards can drop |
| `kinds` | list of card kinds | `[]` | Whitelist: cards of these kinds can drop, e.g. `["character"]` for a character pack. With `cards` empty too, every card of the collection can drop, characters included |
| `image` | path, or omit | `images.pack` | Overlay image of the pack |

### Restricted cards

`availability` says what players can do with a card. It is set on a rarity, for all its cards, and a card can differ from its rarity:

| `availability` | Players can own it | Players can equip or play it |
|----------------|--------------------|------------------------------|
| `normal` | yes | yes |
| `trophy` | yes | no |
| `unobtainable` | no | no |

```toml
[rarities.relic]
name = "Relic"
color = "#B22222"
availability = "unobtainable"  # the bosses' weapons
```

- **Unobtainable cards** never come out of a pack, even if its whitelist names them. They can't be starter cards, and admins can't give them to a player. A pack can't give a rarity of which it has only unobtainable cards. The player page doesn't count them as missing.
- **Trophies** can be in packs and starter cards, and admins can give them. Auto-equip leaves them out, a loadout with one is refused, and a trophy character can't be played or be the `default_character`.
- **Only players are restricted.** Bosses, their allies, [Balancing](admin-area.md#balancing) and the [Simulators](admin-area.md#simulators) can use every card (*Randomize* picks only what players can use).
- **Cards players own already stay theirs** when they are restricted later, but no longer count in their loadouts. Lifting the restriction brings everything back.
- What counts is the rarity in the card's own collection, also if another collection has one with the same key.

Restricted cards have a label on their image, from `texts.restrictions`.

A boss is a card like any other here: with a rarity players can get, a pack without a whitelist can give it away. Nobody can play it, so it would be a trophy. The [Card catalog page](admin-area.md#card-catalog-editor) creates bosses as unobtainable.

## Sprites

The view [`sprites`](combat-overlay.md#sprites) of the combat overlay shows fighters as moving figures. They are put together from still pictures, which the game moves: nobody has to draw an animation. All of them are optional, and paths like `image`.

A character's or boss's `sprite`:

| Key | Without it | Picture |
|-----|------------|---------|
| `head` | The card's image, in a circle | Head and body in one, about as wide as high, looking to the right |
| `hand` | `sprites.hand` in the [settings](settings.md) | One hand, about as wide as high; it is shown twice |
| `hat` | No hat | Sits on the head; about twice as wide as high |

A weapon or other action card has a `held_image`: what is in the hands when it is used. It points to the right, and the hand is at its left end. Who stands on the right side is shown mirrored.

```toml
[[cards]]
id = "sheriff"
kind = "character"
sprite = { head = "images/sheriff_head.png", hat = "images/star_hat.png" }
# ...
```

PNG or WebP with a transparent background fits best, 256 to 512 pixels wide.

## Sharing collections

On the [Card catalog page](admin-area.md#card-catalog-editor), **Export** downloads a collection as one zip file, and **Import a collection** installs such a file.

**The file** contains `collection.toml`, the images its cards and packs use, and `export.toml` (`format`, the version of the file format, which is higher if there are [sprites](#sprites), because older versions of the game can't read those, and `id`, the collection's id). Rewards, commands, settings, player data, comments and other files in the folder are not in it. Before the download, the page points out missing credits, missing images, and images an import would refuse (those are left out).

**Importing** first shows what is in the file: credits, cards, packs, images and problems. Nothing is installed before you confirm. It is then installed completely or not at all, enabled if you want, and used after a restart. Its packs have no rewards yet: set them on [each pack's page](admin-area.md#card-catalog-editor).

- **You already have a collection with this id:** either *update* it, after seeing which cards are new, changed and removed and how many copies players own, or install the file under another id. Updating replaces the whole collection, your own changes included. Players keep their copies; those of cards that still exist stay usable.
- **Updates that don't fit are refused**, e.g. if a reward opens a pack the new version doesn't have. Switch the reward off on the pack's page first.
- **Files from others are not trusted.** Refused are: names leading out of the folder, links, anything but PNG, JPG and WebP images (SVG can contain scripts), images whose content is something else, packs with more than `max_pack_cards` cards, and everything over the [limits](settings.md#settings).

**Nothing is deleted.** *Remove collection*, and updating one, move the old folder to `data/cards/removed/<id>-<date>/`. To get it back, move it to `data/cards/collections/<id>/`. Delete what you don't need any more yourself.

## Older collections

Some names in `collection.toml` changed when action cards came:

| Before | Now |
|--------|-----|
| Kind `trait` | `passive` |
| Kind `burn_trait` | `consumable` |
| `action_types` (of the collection, a rule or an effect) | `fire_modes` |
| `action_type` (of a weapon) | `fire_mode` |

Files with the old names still work, also ones you import: they are converted when they are read. The file itself stays as it is until you save something in the [Card catalog](admin-area.md#card-catalog-editor). Slot groups that accept only weapons don't accept the new action cards; tick *Action* in the character's slots to allow them. A collection exported now can't be imported by an older version of the game.

Settings with the old names are not converted. If you had set one of these, rename it in `config/features/cards.toml`: `trait` and `burn_trait` in `texts.kinds` and `images`, and `action_types` in `new_collection`.

## Moving an old card list

Cards and packs used to be in `config/features/cards.toml`. That file is now refused with a message pointing here. To move them:

1. Create `data/cards/collections/<id>/collection.toml` with a `name`.
2. Move `rarities`, `weapon_types`, `fire_modes`, `cards` and `packs` there, without the `settings.` prefix (`[[settings.cards]]` → `[[cards]]`, `[settings.rarities.rare]` → `[rarities.rare]`). Write out rarities and types you had left at the old defaults. **Keep all ids.**
3. Copy the images next to it, keeping the paths (`assets/cards/images/colt.png` → `images/colt.png` in the folder).
4. In `config/features/cards.toml`, set `collections = ["<id>"]` and prefix the ids in `default_character`, `starter_cards` and the `args.pack` of `open_pack` triggers: `"colt"` → `"<id>/colt"`.
5. Run `uv run tgame check`, then start the system.

The first start with the collection enabled gives the cards players own, their loadouts, chosen characters and duels the new ids, once. The old database is kept as `data/cards.sqlite3.before-collections`. Ids that no enabled collection has stay as they are and are ignored, so **enable the collection before the first start**.

## Pack rolls

A pack first rolls **how many cards** (`amounts`, a weight per count). Then each card is rolled in two steps:

1. **Pick a rarity** by the pack's `rarities` weights.
2. **Pick a card of that rarity** among the cards the pack allows, by the cards' `weight` (default `1`: all equally likely).

Which cards a pack allows is its whitelist: a card is allowed if its `id` is in `cards` **or** its kind is in `kinds`. With both empty, every card of the pack's collection is allowed. [Unobtainable cards](#restricted-cards) never are.

Example: a pack with `amounts = { 1 = 69, 2 = 29, 3 = 2 }` and `rarities = { common = 70, uncommon = 22, rare = 6, epic = 2 }` gives 1 card (69 %), 2 cards (29 %) or 3 cards (2 %); each card is Common (70 %), Uncommon (22 %), Rare (6 %) or Epic (2 %).

A collection is refused with a clear message if a pack gives a rarity (weight above 0) that none of its allowed cards has (or only unobtainable ones), so the configured odds are always the real ones.
