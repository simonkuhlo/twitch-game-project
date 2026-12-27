# Cards

The card game. Viewers open **packs** with channel points, collect **cards** (characters included) and equip them on their **character**. On the [player page](../../docs/guide/player-page.md) they choose one of their characters and equip cards. Viewers **duel** each other from chat: the [combat engine](#combat) simulates the fight and the overlay replays it ([Duels](#duels)). Together they fight a boss in real time ([Boss fights](#boss-fights)); the [`tgame-duel`](#dev-command-tgame-duel) dev command simulates fights without the rest of the system. Why it works the way it does is in the [decisions](../../docs/decisions.md) (#41–#76 and later rows about cards).

| | |
|---|---|
| Feature key | `cards` |
| Package | `tg_feature_cards` |
| Config file | `config/features/cards.toml` (overrides [`defaults.toml`](src/tg_feature_cards/defaults.toml)) |
| Cards and packs | `data/cards/collections/<id>/`, one folder per [collection](#collections). **None ship with the game** |
| Data | `data/cards.sqlite3`: players, their cards and loadouts (see [Data](#data)) |

## Before anyone can play

The game ships without cards. Until an enabled [collection](#collections) has at least one character, every command answers `texts.not_set_up`, redemptions are refunded, the player page says the same, and the log and `tgame check` warn about it. To set it up, click **Setup: Trading card game** in the [manager](../../docs/guide/manager.md#guided-setup). The setup opens in the admin area (`/admin/setup/cards`) and has three steps; no file has to be edited:

| Step | What it does | Done when |
|------|--------------|-----------|
| **Get cards** | Says that no cards are included, and offers to [import a collection](#sharing-collections) or make one. Lists your collections and what they still lack. **Restart now** makes the game use them | The running game has a character and a pack |
| **Make a pack redeemable** | Title and cost of the channel point reward that opens a pack, saved to `config/features/cards.toml`. Can be skipped without Twitch | A running pack has a reward |
| **Open a test pack** | Plays a pack opening on the overlay. Nobody receives the cards | You opened one |

The manager shows the feature as ready when the first step is done. The setup can be opened again at any time.

The same without the setup:

1. Start the system and open the player page's admin area → **Card catalog** ([who is an admin](../../docs/guide/player-page.md#admin-area)).
2. **New collection**: give it a name and an id. It is created with the rarities and types of `new_collection` and enabled.
3. On its tab **Cards**, create at least one character, then weapons, other action cards and passives; on **Packs**, the packs.
4. Restart the system in the manager.
5. Give each pack a channel point reward: open the pack, tick *Redeemable* under **Reward**, *Save reward*, and restart again. More: [`cards.open_pack`](#cardsopen_pack).

If someone gave you an exported collection, use **Import a collection** instead of steps 2 and 3, see [Sharing collections](#sharing-collections).

## Concepts

- **Collection**: a self-contained set of cards and packs with their images, rarities, types and credits, see [Collections](#collections). The **catalog** is what all enabled collections contain together.
- **Card**: a collectible with a `kind` and a **rarity**. **Action cards** are what a character acts with: `weapon` cards attack, `action` cards do anything else, e.g. heal. `passive` cards have an effect that activates on its own, `consumable` cards do too, but are used up when they activate. `character` cards are characters, `boss` cards are characters only [boss fights](#boss-fights) have. All but characters and bosses are **equipable**: they go into slot groups and have a **size** (how much slot capacity they take). Cards can be [restricted](#restricted-cards): trophies can't be used, unobtainable cards never reach a player. Action cards, characters and bosses can have a [passive](#passives): an effect that comes with the card.
- **Pack**: decides how many cards a viewer gets, which cards can drop and how often each rarity drops. It draws only cards of its own collection. Every pack gets its own channel point reward.
- **Character**: a card with base stats and **slot groups** (e.g. 3 weapon slots). A player can play the characters they own a copy of, and always the `default_character`. Every player has one active character, the `default_character` until they choose another one on the player page. If they lose the card of their chosen character, they play the default one again; the choice is kept, so getting the card back brings it back.
- **Inventory**: the cards a player owns, a count per card. (A *collection* is always a set of cards, whoever owns them.)
- **Loadout**: per player and character, which owned cards are equipped in which slot group, in order. Each equipped card uses one owned copy.
- **Duel**: one viewer challenges another in chat, or two who wait for a duel are matched; their active characters fight, and the overlay replays it.
- **Fight**: two (or more) sides of characters with their loadouts, simulated instantly into a **timeline** of events (see [Combat](#combat)).

## Collections

A collection is a folder in `data/cards/collections/` (`data` is `storage.data_dir` in [`app.toml`](../../docs/guide/configuration.md#apptoml)). Its name is the collection's **id** (lowercase letters, digits, `_`):

```
data/cards/collections/western/
  collection.toml      credits, rarities, types, cards, packs
  images/colt.png      any images, named by the cards and packs
```

The [Card catalog page](#card-catalog-editor) creates and edits it; you can also write it by hand. `data/` is not in git: **keep a copy of the folder**.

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

### Cards, packs and rarities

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
| `image` | path, or omit | per kind, see `images` | Image, relative to the collection's folder, e.g. `"images/colt.png"`; it can't be outside of it. A character's image is also used in the duel replay |

Equipable cards (all but characters and bosses) also have:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `size` | number ≥ 1 | `1` | Slot capacity it takes up when equipped |

Action cards (`kind = "weapon"` or `"action"`) also have, see [Action cards](#action-cards):

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `cycle_time` | seconds ≥ 0 | required | Time after a use before the card is ready again |
| `initial_cooldown` | seconds ≥ 0 | `0` | Time after the character entered the fight before the card is ready for the first time |
| `health_below` | percent (above 0, up to 100), or omit | not set | Only ready while the character's health is below this percentage of their max health |
| `max_uses` | number ≥ 1, or omit | not set | At most this many uses per fight, counted for each equipped copy |
| `passive` | table, or omit | not set | What the card does by itself, see below |

Action cards that are no weapon (`kind = "action"`) also have `effects` (list of [effects](#rules), at least 1): what happens when the card is used.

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

Passive cards (`kind = "passive"` or `"consumable"`) also have `rules` (list, default `[]`): what they do in combat, see [Rules](#rules). A card without rules does nothing.

Character cards (`kind = "character"`) and boss cards (`kind = "boss"`) have no `size` and also have, both required:

| Key | Type | Meaning |
|-----|------|---------|
| `stats` | table | `max_health` (> 0), `accuracy` (0–100), `crit_chance` (0–100), `action_rate` (seconds between actions, > 0), `threat` (≥ 0, optional, default `1`: how likely enemies attack this character, see [Targets](#targets)) |
| `slots` | list of slot groups, at least 1 | In order: auto-equip fills the first group with room |

and optionally a `passive` and `targeting`, whom the character prefers to attack (see [Targets](#targets)):

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `prefer` | a [preference](#targets) | `"none"` | Which enemies it prefers |
| `strength` | number ≥ 1 | `5` | The threat of preferred enemies is multiplied by this |

A `passive` (action cards, characters and bosses, see [Passives](#passives)):

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `name` | text | required | Shown on the card, and in the duel replay when it fires |
| `description` | text | `""` | Shown on the card: what it does |
| `rules` | list of rules, at least 1 | required | When it fires and what it does, see [Rules](#rules) |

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

#### Restricted cards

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
- **Only players are restricted.** Bosses, their allies, [Balancing](#balancing) and the [Simulators](#simulators) can use every card (*Randomize* picks only what players can use).
- **Cards players own already stay theirs** when they are restricted later, but no longer count in their loadouts. Lifting the restriction brings everything back.
- What counts is the rarity in the card's own collection, also if another collection has one with the same key.

Restricted cards have a label on their image, from `texts.restrictions`.

A boss is a card like any other here: with a rarity players can get, a pack without a whitelist can give it away. Nobody can play it, so it would be a trophy. The [Card catalog page](#card-catalog-editor) creates bosses as unobtainable.

### Sharing collections

On the [Card catalog page](#card-catalog-editor), **Export** downloads a collection as one zip file, and **Import a collection** installs such a file.

**The file** contains `collection.toml`, the images its cards and packs use, and `export.toml` (`format`, the version of the file format, and `id`, the collection's id). Rewards, commands, settings, player data, comments and other files in the folder are not in it. Before the download, the page points out missing credits, missing images, and images an import would refuse (those are left out).

**Importing** first shows what is in the file: credits, cards, packs, images and problems. Nothing is installed before you confirm. It is then installed completely or not at all, enabled if you want, and used after a restart. Its packs have no rewards yet: set them on [each pack's page](#card-catalog-editor).

- **You already have a collection with this id:** either *update* it, after seeing which cards are new, changed and removed and how many copies players own, or install the file under another id. Updating replaces the whole collection, your own changes included. Players keep their copies; those of cards that still exist stay usable.
- **Updates that don't fit are refused**, e.g. if a reward opens a pack the new version doesn't have. Switch the reward off on the pack's page first.
- **Files from others are not trusted.** Refused are: names leading out of the folder, links, anything but PNG, JPG and WebP images (SVG can contain scripts), images whose content is something else, packs with more than `max_pack_cards` cards, and everything over the [limits](#settings).

**Nothing is deleted.** *Remove collection*, and updating one, move the old folder to `data/cards/removed/<id>-<date>/`. To get it back, move it to `data/cards/collections/<id>/`. Delete what you don't need any more yourself.

### Older collections

Some names in `collection.toml` changed when action cards came:

| Before | Now |
|--------|-----|
| Kind `trait` | `passive` |
| Kind `burn_trait` | `consumable` |
| `action_types` (of the collection, a rule or an effect) | `fire_modes` |
| `action_type` (of a weapon) | `fire_mode` |

Files with the old names still work, also ones you import: they are converted when they are read. The file itself stays as it is until you save something in the [Card catalog](#card-catalog-editor). Slot groups that accept only weapons don't accept the new action cards; tick *Action* in the character's slots to allow them. A collection exported now can't be imported by an older version of the game.

Settings with the old names are not converted. If you had set one of these, rename it in `config/features/cards.toml`: `trait` and `burn_trait` in `texts.kinds` and `images`, and `action_types` in `new_collection`.

### Moving an old card list

Cards and packs used to be in `config/features/cards.toml`. That file is now refused with a message pointing here. To move them:

1. Create `data/cards/collections/<id>/collection.toml` with a `name`.
2. Move `rarities`, `weapon_types`, `fire_modes`, `cards` and `packs` there, without the `settings.` prefix (`[[settings.cards]]` → `[[cards]]`, `[settings.rarities.rare]` → `[rarities.rare]`). Write out rarities and types you had left at the old defaults. **Keep all ids.**
3. Copy the images next to it, keeping the paths (`assets/cards/images/colt.png` → `images/colt.png` in the folder).
4. In `config/features/cards.toml`, set `collections = ["<id>"]` and prefix the ids in `default_character`, `starter_cards` and the `args.pack` of `open_pack` triggers: `"colt"` → `"<id>/colt"`.
5. Run `uv run tgame check`, then start the system.

The first start with the collection enabled gives the cards players own, their loadouts, chosen characters and duels the new ids, once. The old database is kept as `data/cards.sqlite3.before-collections`. Ids that no enabled collection has stay as they are and are ignored, so **enable the collection before the first start**.

## Actions

All are only available while the active scenario includes them. The shipped `config/scenarios.toml` offers `cards.*` in the `lobby` scenario.

### `cards.open_pack`

The viewer opens a pack:

1. The pack is the one named by the trigger's `args.pack` (one trigger per pack, see below).
2. Its cards are rolled (see [Pack rolls](#pack-rolls)).
3. They are added to the viewer's inventory and, with `auto_equip`, equipable cards are put into free matching slots of the viewer's active character. A pulled character card only makes the character playable; the viewer switches to it on the player page.
4. The [`pack_opened`](#cardspack_opened) cue shows them in the overlay.
5. A channel point redemption is marked fulfilled. If something fails before the cards are stored (e.g. the database isn't writable), the handler fails and the game host refunds the redemption; no cue is shown.

There are no default triggers, since no packs ship. The simple way to give a pack a channel point reward is the pack's page in the [Card catalog](#card-catalog-editor). Everything else, like a chat command that opens a pack, goes into the manager's settings or `config/features/cards.toml`, where that page saves its rewards too:

```toml
[[actions.open_pack.triggers]]
kind = "channel_points"
title = "Open Starter Pack"
cost = 300
args = { pack = "western/starter" }
```

Every trigger of this action must have an `args.pack`. A pack that an enabled collection doesn't have is refused when the config is loaded; a pack of a collection that isn't enabled is a warning, and redeeming it is refunded. A pack that no trigger opens is fine (you may only hand it out in the admin area), but the log and `tgame check` name such packs: `No reward or command opens these packs: western/armory`.

Dev console: `open_pack Alice pack=western/starter`, or `open_pack Alice` for the first trigger's pack.

### `cards.show_inventory`

The bot replies in chat, as a reply to the viewer's message, with a link to the player page where the viewer manages their character and inventory:

```
Alice, manage your cards here: http://localhost:8092/f/cards/
```

The URL comes from the running player page (`config/web.toml`), or from `settings.player_page_url` when set as an override. The text comes from `settings.texts.player_page` (`{viewer}`, `{url}`); when no URL is available, `settings.texts.player_page_unavailable` is used.

Default trigger: chat command **`!inventory`**. Dev console: `show_inventory Alice` (the reply is printed as `[chat] ...`).

### `cards.show_loadout`

The bot replies with the viewer's active character and what is equipped:

```
Alice plays Gunslinger: Weapons: Hunting Rifle, Rusty Revolver | Passives: Quick Hand | Consumables: - | Universal: -
```

Default trigger: chat command **`!loadout`**. Dev console: `show_loadout Alice`.

### `cards.duel`

`!duel @name` challenges a viewer; `!duel` alone, or the channel point reward, is an **open challenge**: the viewer waits for anyone. If somebody who fits waits already, the two are matched and fight at once, see [Duels](#duels). Refused (with a chat reply) if the viewer names themselves or someone who has never played, has nothing equipped to attack with, is still in their `cooldown` and nobody fits, or if somebody fits but the arena is full (`max_waiting`). A new challenge replaces the viewer's pending one.

Redemptions are **fulfilled when the viewer gets a duel**, by a match or because someone accepts. In every other case the points are refunded: refused, declined, replaced by a new challenge, nobody came within `challenge_timeout`, a [boss fight](#boss-fights) opens, or the system (or its Twitch service) is stopped. Only after a crash do you have to [refund by hand](../../docs/guide/twitch.md#redemptions-are-handled-exactly-once).

Default triggers: chat command **`!duel`** and the channel point reward **Wait for a duel** (100 points). To change the reward's title or cost, or to remove it, edit the action's triggers in the manager's settings or `config/features/cards.toml`. The list there replaces the default one, so keep the command in it:

```toml
[[actions.duel.triggers]]
kind = "chat_command"
command = "duel"

[[actions.duel.triggers]]
kind = "channel_points"
title = "Wait for a duel"
cost = 250
```

The reward is on your channel whenever the action is available (not during a boss fight), also before you have any cards; redeeming it is refunded then. A reward with `requires_input = true` works like `!duel @name`: the viewer types who they challenge.

Dev console: `duel Alice @bob`, `duel Alice`.

### `cards.accept_duel`

Accepts the oldest challenge addressed to the viewer, or else the oldest open challenge (not their own). The fight is simulated and stored at once, consumables are used up, and the replay is queued for the overlay. Refused if there's no challenge for the viewer, if one of the two has nothing equipped to attack with, or if the arena is full (`max_waiting` replays already wait). A refusal never uses up the challenge: it stays open, for others too, until it times out. If several viewers accept the same challenge at once, one gets the duel and the others get the next challenge open to them, if there is one.

Default trigger: chat command **`!accept`**. Dev console: `accept_duel Bob`.

### `cards.decline_duel`

Declines the oldest challenge addressed to the viewer. Open challenges can't be declined; they expire.

Default trigger: chat command **`!decline`**.

### `cards.duel_stats`

Replies with the viewer's wins, losses and draws, or another viewer's with `!duelstats @name`:

```
Alice: 3 wins, 1 losses, 0 draws.
```

Default trigger: chat command **`!duelstats`**.

### `cards.duel_leaderboard`

Replies with the `leaderboard_size` players with the most wins (then fewest losses):

```
🏆 Top duelists: 1. Alice (3W/1L), 2. Bob (1W/3L)
```

Default trigger: chat command **`!leaderboard`**.

### `cards.open_boss_fight`

Opens the sign-up for a [boss fight](#boss-fights). Available while a [setup](#boss-fight-page) that works is saved and no boss fight is going on. A redemption is fulfilled at once.

Usually you open it on the admin area's [Boss fight](#boss-fight-page) page instead. No default triggers: whoever can use a command or reward for this action can start a boss fight. Dev console: `open_boss_fight`.

### `cards.join_boss_fight`

The viewer joins the [boss fight](#boss-fights): during the sign-up, or later while the fight runs. Refused with a chat message if they take part already (each viewer joins once per fight, also after dying), have no action card equipped, or the fight is full.

The action, and with it the reward, is available **only from the sign-up to the end of the fight**, and not while it is full. Redemptions are **fulfilled when the fight has ended**. The points are refunded if the viewer is refused or no longer has an action card when the fight starts, if the fight is cancelled or fails, or if the system (or its Twitch service) is stopped. If only the Twitch service is restarted, the fight goes on, and who was refunded still takes part. Only after a crash do you have to [refund by hand](../../docs/guide/twitch.md#redemptions-are-handled-exactly-once).

Default trigger: the channel point reward **Join boss fight** (100 points). Change it like [the reward for duels](#cardsduel). Dev console: `join_boss_fight Alice`.

## Pack rolls

A pack first rolls **how many cards** (`amounts`, a weight per count). Then each card is rolled in two steps:

1. **Pick a rarity** by the pack's `rarities` weights.
2. **Pick a card of that rarity** among the cards the pack allows, by the cards' `weight` (default `1`: all equally likely).

Which cards a pack allows is its whitelist: a card is allowed if its `id` is in `cards` **or** its kind is in `kinds`. With both empty, every card of the pack's collection is allowed. [Unobtainable cards](#restricted-cards) never are.

Example: a pack with `amounts = { 1 = 69, 2 = 29, 3 = 2 }` and `rarities = { common = 70, uncommon = 22, rare = 6, epic = 2 }` gives 1 card (69 %), 2 cards (29 %) or 3 cards (2 %); each card is Common (70 %), Uncommon (22 %), Rare (6 %) or Epic (2 %).

A collection is refused with a clear message if a pack gives a rarity (weight above 0) that none of its allowed cards has (or only unobtainable ones), so the configured odds are always the real ones.

## Loadouts and auto-equip

A slot group holds cards up to its `amount`: every equipped card takes up its `size`. A group accepts the card kinds listed in its `kinds` (empty: any equipable kind). Characters and bosses never go into slots.

With `auto_equip = true`, each new equipable card (but no [trophy](#restricted-cards)) goes into the **first** slot group (in the character's order) that accepts its kind and still has room. If none has room, the card only goes to the inventory. A card is equipped at most as often as the player owns it.

Loadouts are stored by card and slot group `id`. If the config changes (a card or group removed, a group made smaller, a card [restricted](#restricted-cards)), the parts of a loadout that no longer fit are ignored, not deleted: undoing the change brings them back.

## Duels

1. **Challenge.** `!duel @bob` challenges Bob; `!duel` alone or the reward *Wait for a duel* challenges anyone. Both need something to attack with: a weapon, or another action card that damages enemies. A challenge waits `challenge_timeout` seconds; it then expires without a message. Between two challenges, a viewer waits `cooldown` seconds.
   - **Match.** If a fitting challenge waits already, the duel starts without `!accept`, whatever the `cooldown`. For a viewer who wants anyone, that is the oldest challenge addressed to them, or else the oldest open one. For a viewer who names somebody, it is that player's challenge, if it is open or addressed to the viewer. Someone who waits but can't attack any more is passed over.
2. **Answer.** Bob types `!accept` or `!decline`; an open challenge is accepted by whoever types `!accept` first and can attack. Pending challenges live in memory: a restart forgets them.
3. **Fight.** On accept, both players' **active characters** (see [Concepts](#concepts)) with their current loadouts fight (the challenger is side 0). The fight is [simulated](#combat) right away; its result is stored and used-up consumables are removed from the inventory (and from loadouts holding more copies than are left), in one transaction.
4. **Replay.** The [`cards.duel`](#cardsduel) cue replays the fight in the overlay. Replays play **one after another**: at most `max_waiting` wait while one plays; accepting more is refused ("the arena is full"). Chat gets `starting` when a replay begins and the result (`won` or `draw`) when it ends, so chat doesn't spoil the fight. `!duelstats` already counts a duel whose replay is still waiting.
5. **Glory only.** Duels change no cards except used-up consumables; they count wins, losses and draws.

**During a [boss fight](#boss-fights)**, from the opening of its sign-up to its end, there are no duels: the actions `duel`, `accept_duel` and `decline_duel` are off, and so is the reward. Challenges that wait when the sign-up opens are cancelled, and paid ones refunded. Duels fought before are still shown, before the boss fight starts. The admin area plays no test duels meanwhile.

**Replay speed** is set in `[settings.duels.replay]`: `speed = 1` replays in real combat time (the default), `speed = 2` twice as fast. With `max_seconds` set, longer fights are sped up so the fight part takes at most that long.

**What the replay looks like** is up to the cue's template, which you design in the [combat lab](#combat-lab): layout, how used cards are shown, how fighters and action cards show their progress, and the look of attacks. The settings only say what the replay tells: its speed and times, what counts as fast, and what is too fast to follow. The [Simulators](#simulators) page plays a test duel with settings you haven't saved yet.

## Boss fights

Viewers fight a boss together, in real time. The boss is a card of the kind `boss` with cards in its slots. An admin chooses both on the [Boss fight page](#boss-fight-page), from all enabled collections, and can put allies on the viewers' side. The boss fights by the same rules as everybody else, and doesn't get stronger with more fighters.

1. **Sign-up.** [`open_boss_fight`](#cardsopen_boss_fight) opens it for `sign_up_seconds`. Viewers join with the reward *Join boss fight*. There are [no duels](#duels) from now until the end. If duel replays are still playing when the time is up, the fight waits for them, and viewers can still sign up. If nobody can fight at the end, there is no fight.
2. **Start.** Everybody who signed up fights with their active character and the loadout they have **at this moment**, so they can still change it during the sign-up. Everybody needs an action card, but it doesn't have to attack: healing the others counts too. Who has none equipped any more is left out and refunded, but may join again.
3. **Joining late.** Until the end, others can join with the same reward. They enter at once, with full health and the loadout they have then ([details](#step-by-step)). There is room for `max_fighters` in total: those who died count too.
4. **The fight** runs on the [combat engine](#combat), kept in step with the real clock. A loadout changed during the fight counts only for the next one.
5. **The end.** The viewers win if the boss dies. The boss wins if all viewers are dead, or if it is still alive after `time_limit` seconds. If the boss and the last fighter die together, it is a draw. The fight is [stored](#data), and the consumables that fired are used up, both or neither. The result is posted in chat and shown in the overlay for `overlay.outro_ms`. Only then are duels and the next boss fight possible.

The overlay shows all of it, from the sign-up to the result, with the live cue [`cards.boss_fight`](#cardsboss_fight).

**Allies** are fighters of the streamer, each with a name, a character or boss, and any cards, e.g. to help when few viewers are there. They fight from the start of the fight and count as nobody: they take none of the `max_fighters` places, a fight doesn't start with them alone, and it is lost when all viewers are dead, however many allies are left. Texts that count or name fighters mean the viewers. Allies are not stored with the fight. There can be up to `max_allies`; none is fine.

The [admin area](#boss-fight-page) opens the sign-up, starts the fight before the time is up, pauses it and cancels it. During a **pause**, the time of the sign-up or the fight stands still, but viewers can still join. A **cancelled** fight has no result: everybody is refunded, no consumables are used up, and nothing is stored.

There is one boss fight at a time. It lives in memory: if the system stops, the fight is lost and everybody is refunded. A fight that doesn't reach its end is not stored and uses up no consumables. The [admin area](#admin-area) shows the finished ones of each player.

### Moving an old boss

The settings `boss` and `loadout` of `[settings.boss_fight]` are gone; the config is refused while they are there. To move a boss:

1. Remove both from `config/features/cards.toml`.
2. In the boss's `collection.toml`, change its `kind` from `"character"` to `"boss"`. Keep its id: the fights already stored refer to it. Players who own a copy keep it, but can't play it any more. If it was the only card of its rarity in a character pack, add another one. If players should never get it or its cards, make them [unobtainable](#restricted-cards).
3. Start the system, choose the boss and its cards on the [Boss fight page](#boss-fight-page) and save.

## Combat

Fights are **simulated instantly** on a virtual clock and produce a **timeline** of events, which the overlay replays (see [Duels](#duels)). The engine is pure code without IO (`domain/combat/`): the same seed always gives the same fight. Rules are in [`settings.combat`](#settings). The same engine can also run a fight [step by step](#step-by-step), as [boss fights](#boss-fights) do.

### How a fight runs

1. **Initiative**: a random order of all fighters, rolled once per fight. Whenever several things happen at the same moment, it decides who goes first, so no side has a built-in advantage.
2. **Combat start**: every `combat_start` [rule](#rules) fires, in initiative order. Then every fighter starts with their max health.
3. **The character loop**: each fighter waits for their **action rate**, then acts, then waits again. The action is to use the **first ready [action card](#action-cards)** in slot order (slot groups in the character's order, cards in slot order). If none is ready, the fighter does nothing and waits again. The wait after an attack counts modifiers filtered to the weapon just used (that's how [Fanning](#example-cards) speeds up revolvers). Everyone's first action comes after one wait.
4. **Targets**: every attack goes to a random living enemy, see [Targets](#targets).
5. **End**: as soon as only one side has living fighters, it wins (`victory`). Fighters with `support` (the allies of a [boss fight](#boss-fights)) fight like everybody else, but don't keep their side alive: it has lost when all others on it are dead. If the last fighters of all sides die together, it is a draw (`no_survivors`). A fight still running after `time_limit` seconds ends then (`time_limit`), e.g. when nobody can attack: in a **draw**, or with the side `time_limit_winner` as the winner.

At the same moment, cooldowns and modifiers running out come before actions: a card that gets ready at 2.0 s can be used by an action at 2.0 s. A dead fighter doesn't act anymore.

### Step by step

`simulate()` runs a whole fight at once. `Combat` runs the same fight in steps, for fights that go along with a real clock:

```python
combat = Combat(sides, rules, random.Random(seed))
combat.advance(12.5)  # everything up to and including 12.5 s of combat time
combat.join(fighter, side=0)  # somebody enters the running fight
events = combat.take_events()  # what happened since the last call
health = combat.health()  # fighter id → health and max health now
if combat.ended:
    result = combat.result()
```

- The engine knows no real time: whoever runs the fight decides when to advance it. A fight that isn't advanced is **paused**.
- How a fight is cut into steps never changes it.
- **Joining late**: the fighter starts with full health and acts after one action rate, like everyone at the start. The `initial_cooldown` of their cards starts when they join. Their own `combat_start` rules fire when they join; those of the other fighters don't fire again, so a Smoke Bomb from the start doesn't affect them. They are last in the initiative order, and can be attacked right away.
- **Rebuilding**: what came from outside is recorded in `combat.inputs` with its combat time. `simulate(sides, rules, random.Random(seed), inputs)` gives the same fight again; `Combat.replay(inputs)` does it for one that isn't over, which then goes on.

### Targets

Every attack picks its target anew: a random living enemy, weighted by **threat**. With threat 5 in a team of 10 whose others have 1, a fighter gets 5 of 14 attacks on average, about 36 %. A fighter with threat 0 is only attacked when no living teammate has any.

Threat is a [stat](#stats-and-modifiers), so cards can change it. This taunt draws attacks for 10 seconds:

```toml
rules = [
  { on = "combat_start", effects = [{ type = "modify", stat = "threat", multiply = 5, duration = 10 }] },
]
```

A character can have a **preference**, which gives e.g. a boss its own personality. The threat of the preferred enemies is multiplied by `strength`, so taunts work against every character. If several enemies are equal, all of them are preferred.

```toml
targeting = { prefer = "lowest_health", strength = 5 }
```

| `prefer` | Prefers |
|----------|---------|
| `none` | Nobody in particular |
| `lowest_health` | Who has the smallest share of their max health left |
| `highest_health` | Who has the largest share of their max health left |
| `last_target` | Whom the character attacked last (hit or not) |
| `most_damage` | Who has dealt the character the most damage in this fight |

The effect [`set_targeting`](#rules) changes the preference during a fight. This boss goes for whoever hurt it the most once it is below 30 % health:

```toml
rules = [
  { on = "damage_taken", health_below = 30, max_fires = 1, effects = [{ type = "set_targeting", prefer = "most_damage", strength = 10 }] },
]
```

In a duel there is only one enemy, so none of this matters there. Code: `domain/combat/targeting.py`; a new preference is a name in `Preference` (`domain/rules.py`), a score there and a text in the rule builder (`pages/catalog/rules.js`).

### Action cards

What a character does on its turn is up to its action cards. It goes through them in slot order and uses the first one that is **ready**. So the order is a priority: put the card with conditions first, and one that is always ready last. A card is ready if all of this is true:

- It isn't cooling down: `cycle_time` after its last use, `initial_cooldown` at the start (and for a weapon, it isn't reloading).
- The character's health is below `health_below` percent.
- It was used less than `max_uses` times in this fight. A copy that is used up stays equipped, and its passive goes on working. Unlike a consumable, it is there again in the next fight.
- It **would do something**. A card is skipped if it only heals and everybody it reaches is unhurt, or if it reaches nobody, like one for allies in a duel. One effect that does something is enough. Weapons always do something.

This card heals in an emergency, at most twice per fight:

```toml
[[cards]]
id = "field_dressing"
name = "Field Dressing"
description = "Bandages for 25 health."
kind = "action"
rarity = "common"
cycle_time = 3
health_below = 60
max_uses = 2
effects = [{ type = "heal", amount = 25 }]
```

**Using a weapon** is described [below](#use-weapon). **Using any other action card** makes its `effects` happen, in order, and then starts its `cycle_time`. The effects are the same as in [rules](#rules), with two exceptions: `block` needs a hit to stop, and `any_weapon` isn't needed, since they count for the whole character. It is no attack: it can't miss, and rules like `hit` or `before_attack` don't react to it.

The character's action rate comes on top: after any action, it waits before the next one.

In the code, `ActionCard` (`domain/cards.py`) has what all of them share, `WeaponCard` and `AbilityCard` what using them does. When one is ready is `Combat.is_ready` in `domain/combat/engine.py`.

### Use weapon

The steps, in order:

1. **Prerequisites**: a weapon without loaded ammo goes straight to step 7 (it reloads). Weapons start loaded, and a weapon is only ready with ammo, so this doesn't happen in practice.
2. **Ammo**: one ammo is used, unless `max_loaded_ammo = 0` (infinite).
3. **Hit roll**: hit chance = character `accuracy` × weapon `accuracy` (both in percent, with modifiers), e.g. 80 % × 75 % = 60 %. A miss goes to step 7.
4. **Base damage**: the weapon's `damage`, with modifiers.
5. **Crit roll**: chance = the character's `crit_chance` (with modifiers, including ones filtered to this weapon). A critical hit multiplies the damage by the weapon's `crit_multiplier`. Then the target's `incoming_hit` or `incoming_crit` rules fire; if one **blocks** the hit, it deals no damage and counts neither as a hit nor as a miss for any rule (go to step 7).
6. **Apply damage** to the target.
7. **End action**: with ammo left (or infinite), the weapon is **cycling** for its `cycle_time`; without, it is **reloading** for its `reload_time`, is then loaded again and cycles once more. After the last of its `max_uses`, it does neither.

Weapon states: `ready` → `cycling` → `ready`, or `ready` → `reloading` → `cycling` → `ready`. A weapon can only be used while `ready`.

### Stats and modifiers

Every stat used in combat is `(base + sum of adds) × product of multiplies` of the fighter's current modifiers for that stat, then kept within its limits: percentages 0–100, times and damage at least 0, max health at least 1, the action rate at least `min_action_rate`.

| Stat | Base value | |
|------|------------|---|
| `max_health` | character `stats.max_health` | Fighters start with the value they have after the `combat_start` effects. A later change moves the limit for healing and what `health_below` compares with. Nobody has more health than their max health: when it drops below the health they have (a modifier lowers it, runs out or is reset), their health drops to it too. This is no damage: no rule reacts to it, and nobody dies of it. A higher max health alone gives no health |
| `accuracy` | character `stats.accuracy` | Part of the hit chance |
| `crit_chance` | character `stats.crit_chance` | Chance that a hit is critical |
| `action_rate` | character `stats.action_rate` | Seconds between actions |
| `threat` | character `stats.threat` | How likely enemies attack the fighter, see [Targets](#targets). Can't be limited to weapons |
| `damage` | weapon `damage` | |
| `weapon_accuracy` | weapon `accuracy` | Part of the hit chance |
| `crit_multiplier` | weapon `crit_multiplier` | |
| `cycle_time` | action card `cycle_time` | Counts for all action cards, unless the modifier is limited to weapons. Doesn't change an `initial_cooldown` |
| `reload_time` | weapon `reload_time` | |

A modifier can be limited to weapons (`weapon_types`, `fire_modes`): then it only counts while the stat is used for such a weapon, for an attack with it or the wait after that attack. Without a weapon involved (e.g. the wait after doing nothing), such modifiers don't count.

### Rules

Passive cards and consumables do what their `rules` say. A rule fires **on** a trigger and runs its **effects**:

```toml
rules = [
  { on = "hit", effects = [{ type = "modify", stat = "crit_chance", add = 4, stack = "unnamed", max_stacks = 10 }] },
  { on = "miss", effects = [{ type = "reset", stack = "unnamed" }] },
]
```

A rule, an entry of `rules`:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `on` | trigger, see below | required | When the rule fires |
| `weapon_types` | list of `weapon_types` | `[]` | Only for attacks with such weapons: the owner's own weapon, or for `incoming_hit` / `incoming_crit` / `damage_taken` / `lethal_damage` the attacker's. Not allowed with `combat_start` |
| `fire_modes` | list of `fire_modes` | `[]` | Same, by fire mode |
| `health_below` | percent (above 0, up to 100) | not set | Only with `damage_taken`: fires only while the owner's health is below this percentage of their max health |
| `max_fires` | number ≥ 1 | not set | At most this often per fight, counted for each rule and each equipped copy. Not allowed on consumables, which fire only once anyway |
| `any_weapon` | `true` / `false` | `false` | Only in an action card's [passive](#passives) |
| `effects` | list of effects, at least 1 | required | What happens, in order |

Triggers (`on`):

| Trigger | Fires |
|---------|-------|
| `combat_start` | Once, before anybody acts. For lasting effects |
| `before_attack` | Before each of the owner's attacks (after the weapon is picked) |
| `after_attack` | After each of the owner's attacks (after the weapon starts cycling or reloading) |
| `hit` | The owner's attack hit (also on critical hits) |
| `crit` | The owner's attack hit critically (after `hit`) |
| `miss` | The owner's attack missed |
| `incoming_hit` | The owner is about to be hit by a **non-critical** hit, before any damage. Once a rule blocks it, further `incoming_hit` rules don't fire |
| `incoming_crit` | Same for a **critical** hit (`incoming_hit` doesn't fire for it) |
| `damage_taken` | The owner was hit, or damaged by a `damage` effect, and survived. Not for damage from a [reaction](#reactions) |
| `lethal_damage` | That would kill the owner. If an effect sets their health above 0, they survive; further `lethal_damage` rules then don't fire |

Effects, told apart by `type`. [Action cards](#action-cards) that are no weapon use them too, without a rule:

| `type` | Keys | Effect |
|--------|------|--------|
| `"modify"` | `stat` (see [Stats](#stats-and-modifiers)), `add` (default `0`), `multiply` (≥ 0, default `1`), `duration` (seconds; omitted: until the fight ends), `target` (`"self"`, `"allies"`, `"enemies"` or `"all"`; default `"self"`), `weapon_types` / `fire_modes` (limit the modifier to such weapons), `stack` (a name; optional), `max_stacks` (default `1`) | Adds a modifier. Needs `add` or `multiply`. Modifiers with the same `stack` name on one fighter are stacks of one effect: at most `max_stacks`, one more replaces the oldest. `any_weapon` (only in an action card's [passive](#passives)). `allies` (the owner's teammates, **without the owner**), `enemies` and `all` (everybody, with the owner) mean the living fighters at that moment |
| `"reset"` | `stack`, `target` (default `"self"`) | Removes all stacks with that name |
| `"set_health"` | `health` (> 0) | Sets the owner's health, at most their max health. On `lethal_damage` it saves them |
| `"heal"` | `amount` (> 0), `target` (default `"self"`) | Gives health back, up to the max health. On `lethal_damage` it saves the owner; the dead stay dead. Not with `combat_start` |
| `"damage"` | `amount` (> 0), `target` (default `"self"`) | Takes health without an attack: always hits, never critically, can't be blocked, and `hit` rules don't react to it. Counts for the [preference](#targets) `most_damage`. Not with `combat_start` |
| `"set_targeting"` | `prefer` (see [Targets](#targets)), `strength` (≥ 1, default `5`), `duration` (seconds; omitted: until the fight ends) | Changes whom the owner prefers to attack. The newest one counts; when it runs out, the one before it does again, and in the end the character's own `targeting` |
| `"block"` | | Only with `incoming_hit` / `incoming_crit`: stops that hit, so it deals no damage |

**Consumables** (`kind = "consumable"`) are used up the first time any of their rules fires: they don't fire again in that fight, and the fight's result lists them per fighter (after a [duel](#duels) or a finished [boss fight](#boss-fights), one copy each is then removed from the inventory). Each equipped copy fires on its own.

An effect on the whole team, owner included, is two effects, one for `self` and one for `allies`:

```toml
rules = [
  { on = "combat_start", effects = [
    { type = "modify", stat = "accuracy", add = 10 },
    { type = "modify", stat = "accuracy", add = 10, target = "allies" },
  ] },
]
```

In a duel nobody has allies, so an effect for them does nothing. The rule still fires, and a consumable is still used up.

#### Reactions

What a `damage_taken` or `lethal_damage` rule causes is a reaction, e.g. hitting back or exploding on death. Reactions can cause further ones, within limits, so that rules never trigger each other forever:

- Damage dealt by a reaction fires no `damage_taken` rules. Two fighters who both hit back do so once per attack.
- `lethal_damage` rules fire once per fighter until everything that followed from the first damage is over. So an explosion can set off the next one, but a fighter saved in the middle of it dies if it hits them again.

The fight ends only after that: whoever takes the last enemy along gets a draw, and wins if their rules also save them.

An `incoming_hit` or `incoming_crit` rule can kill the attacker; the shot already on its way still lands.

A rule with a weapon filter doesn't react to `damage` effects, since no weapon is involved.

### Passives

Action cards, characters and bosses can have one `passive`: a name, a description and `rules`, which work like those of a passive card (same triggers and effects). It comes with the card, takes no slot and is never used up.

```toml
[cards.passive]
name = "Zeroed In"
description = "Every hit with this rifle adds 4 damage to it, up to 5 times. A miss resets it."
rules = [
  { on = "hit", effects = [{ type = "modify", stat = "damage", add = 4, stack = "zeroed_in", max_stacks = 5 }] },
  { on = "miss", effects = [{ type = "reset", stack = "zeroed_in" }] },
]
```

- **A character's passive** works for the whole fighter, like an extra passive card.
- **A weapon's passive** works while the weapon is equipped, ready or not, and concerns **only that weapon**: rules about the owner's attacks (`before_attack`, `after_attack`, `hit`, `crit`, `miss`) react to attacks with it, and `modify` effects count only for it. `any_weapon = true` opts out, separately for what it reacts to and what it changes:
  - on a **rule**: it reacts to attacks with any of the owner's weapons;
  - on a **`modify` effect**: the modifier counts for the whole fighter. Needed for `max_health`, `threat` and for every `target` other than `"self"`.
- **The passive of another action card** concerns only that card in the same way. Since the card never attacks, rules about the owner's attacks need `any_weapon = true`, and without it `modify` can only change its `cycle_time` and the `action_rate` after using it.
- **Two copies of an action card** work separately: each has its own `max_fires` count and its own stacks, and `reset` removes only the stacks its own copy added. Stacks of passive cards, consumables, characters and the effects of used action cards are shared by name.
- **Order**: when several rules fire on the same trigger, the character's passive comes first, then the action cards' passives in slot order, then the passive cards and consumables. So a passive that saves its owner fires before a consumable is used up.
- An own-weapon `action_rate` modifier counts for the wait after an attack with that weapon, like a modifier with a weapon filter.
- Without `max_fires`, a character with a `lethal_damage` → `set_health` rule can't be killed.

Settings that could never work fail at startup, e.g. a weapon's passive that changes `max_health` or `threat` without `any_weapon`, or whose weapon filter leaves out its own weapon.

Cards are checked at startup: an unknown trigger, stat, effect type, weapon type or fire mode fails with a message naming the card.

### Example cards

What rules can express:

| Card | Rules |
|------|-------|
| Quick Hand | `combat_start`: `action_rate` × 0.8 |
| Scoped Weapon | `combat_start`: `accuracy` + 10 and `crit_chance` + 15 for rifles; `action_rate` × 1.15 |
| Fanning | `combat_start`, for double action revolvers: `action_rate` × 0.5, `cycle_time` × 0.5, `weapon_accuracy` × 0.7 |
| Unnamed | `hit`: `crit_chance` + 4, stacking up to 10 times; `miss`: reset the stacks |
| Thick Skull | `incoming_crit`, `max_fires` 1: block |
| Smoke Bomb (consumable) | `combat_start`: enemies' `accuracy` × 0.6 for 3 seconds |
| Resilience (consumable) | `lethal_damage`: health set to 1 |

And action cards that are no weapon:

| Card | When it is ready | Effects |
|------|------------------|---------|
| Field Dressing | `health_below` 60, `max_uses` 2, `cycle_time` 3 | `heal` 25 |
| Dynamite | `initial_cooldown` 5, `cycle_time` 8 | `damage` 15 to `enemies` |

### Example passives

| Card | Passive | Rules | Shows |
|------|---------|-------|-------|
| Heirloom Rifle | Zeroed In | `hit`: `damage` + 4, stacking up to 5 times; `miss`: reset the stacks | Only its own weapon, stacks |
| Parade Sabre | Hand Guard | `combat_start`: `max_health` + 20 with `any_weapon` | An effect beyond the weapon |
| Backup Derringer | Covering Fire | `hit` with `any_weapon`: its own `reload_time` × 0.85, stacking up to 4 times | A rule reacting to all weapons |
| Dynamite (action card) | Short Fuse | `damage_taken`: its own `cycle_time` × 0.9 | A passive of a card that isn't a weapon |
| Survivor (character) | Not Today | `lethal_damage`, `max_fires` 1: health set to 1 | A limit per fight |
| Duelist (character) | Adrenaline Rush | `crit`: `action_rate` × 0.6 for 2 seconds; another critical hit starts the 2 seconds anew | A character passive without a limit |

### Timeline

A fight returns its result: `winner` (index of the winning side, `null` for a draw), `duration` (seconds), `health` and `burned` per fighter id, and `timeline`, the events in the order they happened. Every event has `t` (seconds of combat time) and `type`; fighters and cards are named by id. A fighter's `id` is the viewer's id in a duel, and the same as the name in the simulators, the combat lab and `tgame-duel`, where names must differ. Code: `domain/combat/timeline.py`.

| `type` | Fields | When |
|--------|--------|------|
| `combat_started` | `fighters` (per fighter: `id`, `name`, `side`, `character`, `max_health`, `action_cards`, `passives`), `initiative` | First event |
| `fighter_joined` | `fighter` (the same fields as in `combat_started`) | A fighter entered the [running fight](#step-by-step); the effects of their `combat_start` rules follow |
| `waiting` | `fighter`, `until`, `base_rate` (the character card's action rate), `lasting_rate` (the action rate without temporary effects) | A fighter starts waiting for their next action; `until - t` is the action rate that counts for this wait |
| `idled` | `fighter` | A fighter's turn came, but none of their action cards was ready |
| `rule_fired` | `fighter`, `card`, `trigger` | A [rule](#rules) fired (`card`: the passive card or consumable, or the card whose passive it is); its effects follow |
| `modifier_added` | `fighter` (who it applies to), `source`, `card`, `stat`, `add`, `multiply`, `weapon_types`, `fire_modes`, `only_slot` (the only action card it counts for, from its own [passive](#passives); `null`: all), `until` (or `null`), `stacks` | A `modify` effect |
| `modifier_ended` | `fighter`, `card`, `stat`, `reason` (`expired` or `reset`), `count` | A modifier ran out or was reset |
| `attack` | `fighter`, `target`, `weapon`, `slot`, `hit_chance`, `hit`, `crit`, `blocked` (a rule stopped the hit; `damage` is then 0), `damage`, `target_health` (after the damage, at least 0), `ammo` (left, `null` for infinite) | A weapon was used |
| `action_used` | `fighter`, `card`, `slot` | An action card that is no weapon was used; its effects follow |
| `used_up` | `fighter`, `card`, `slot` | An action card reached its `max_uses` |
| `cycling` | `fighter`, `card`, `slot`, `until` | An action card starts cooling down: after a use (a weapon that is empty reloads first), and at the start with an `initial_cooldown` |
| `reloading` / `reloaded` | `fighter`, `weapon`, `slot` (and `until`) | A weapon starts and finishes reloading |
| `health_set` | `fighter`, `card`, `health` | A `set_health` effect |
| `health_capped` | `fighter`, `health` (after it: their max health now) | A fighter's max health dropped below the health they had, see [Stats](#stats-and-modifiers) |
| `healed` | `fighter` (who was healed), `source` (whose card did it), `card`, `amount` (what they really got), `health` (after it) | A `heal` effect. Nothing for fighters with full health |
| `damage_dealt` | `fighter` (who was damaged), `source`, `card`, `damage`, `health` (after it, at least 0) | A `damage` effect |
| `targeting_set` | `fighter`, `card`, `prefer`, `strength`, `until` (or `null`) | A `set_targeting` effect |
| `targeting_ended` | `fighter`, `card`, `prefer` | A `set_targeting` effect ran out |
| `card_burned` | `fighter`, `card` | A consumable was used up; its effects follow |
| `died` | `fighter` | |
| `combat_ended` | `winner`, `reason` (`victory`, `no_survivors` or `time_limit`) | Last event |

### Dev command: `tgame-duel`

Simulates duels with the enabled collections and the configured rules, without starting anything else:

```
uv run tgame-duel <fighter> <fighter> [--seed N] [--runs N] [--config DIR] [--data DIR]
```

A fighter is `<character>:<card>,<card>,...`, with prefixed ids. `--config` and `--data` are the config and data folders (default `config` and `data`). The cards go into the character's slot groups like [auto-equip](#loadouts-and-auto-equip) does; cards that don't fit are an error. With `--runs 1` (the default) it prints the timeline; with more, the win rates. Without `--seed` a random seed is used and printed, so a fight can be repeated.

This is the drifter of the [`western` collection above](#collections) with two Colts against one with a single Colt:

```
> uv run tgame-duel western/drifter:western/colt,western/colt western/drifter:western/colt --seed 3
   0.00s  Fight! Drifter 1 (side 0, 100 HP): Colt, Colt; Drifter 2 (side 1, 100 HP): Colt. Initiative: Drifter 2, Drifter 1
   0.00s  Drifter 1: acts next at 1.00s
   ...
   1.00s  Drifter 2 -> Drifter 1 with Colt (56%): miss, ammo 5
   1.00s  Drifter 2: Colt cycling until 1.50s
   1.00s  Drifter 2: acts next at 2.00s
   1.00s  Drifter 1 -> Drifter 2 with Colt (56%): hit 30.0, Drifter 2 at 70.0, ammo 5
   ...
   5.00s  Drifter 2 dies
   5.00s  Fight over (victory): side 0 wins
(seed 3)

> uv run tgame-duel western/drifter:western/colt,western/colt western/drifter:western/colt --runs 1000 --seed 1
1000 duels:
  Drifter 1: 581 wins (58.1%)
  Drifter 2: 419 wins (41.9%)
  Draws: 0 (0.0%)
  Average length: 5.6s
(seeds 1-1000)
```

Each run uses the next seed, so `--seed 5 --runs 1` repeats the sixth fight of `--seed 1 --runs 10`.

## Combat lab

A page to design what the duel replay looks like. It replays fights with pause, slow motion and scrubbing, and writes the finished look to a file the game uses. It isn't part of the running game; both can run at the same time.

```
uv run tgame-combat-lab [--port N] [--no-browser] [--fights FILE] [--config DIR] [--data DIR] [--assets DIR]
```

On Windows you can also double-click [`features\cards\scripts\combat-lab.cmd`](scripts/combat-lab.cmd). It takes the same options and works like the game's own [shortcuts](../../docs/guide/cli.md#shortcuts-windows): the window stays open if it ended with an error.

It opens `http://127.0.0.1:8095/` (only this computer can reach it) and uses the enabled collections and the configured rules. What you see is what the overlay shows: the lab uses the same replay data, template and template engine. **Playback** is slow motion for everything; at 1x it plays like on the overlay. Stop it with Ctrl+C.

| Part | What it is for |
|------|----------------|
| **Fight** | *Every attack* shows a miss, a block, a hit and a critical hit in turn, as shots and as melee. The others are simulated fights from [`lab/fights.toml`](src/tg_feature_cards/lab/fights.toml), or your own file with `--fights`. The shipped ones (*Random …*) have random characters and cards of your enabled collections; fights with cards of your own go into a file of yours. Every fight has a fixed seed, so it stays the same between starts until you change the cards or the combat rules. A fight with a card you don't have is left out. How to write one is at the top of the file |
| **Presentation** | Layout (compact box, full screen, or a small box in a corner), scale, gap between the sides. The background is only for the lab |
| **Components** | How used cards are shown (they flash, the whole loadout is visible, or action cards are visible and passives flash), the action rate (around the portrait, a badge, off), cycling and reloading (ring, bar, off). |
| **Effects** | The look of shots (tracer, smoke trail, flash and impact) and melee attacks (slash, lunge and slash, swung weapon), how a fight starts (fade in, entrance, face-off) and how it ends (banner, the winner steps forward, stamp). Choosing a start or an end plays it |

The framed *settings of the game* in each tab (fight speed, times for the start and the end, …) are there to try out. They start with your saved settings and aren't part of the look: save them on the [Simulators](#simulators) page.

**Exporting a look:**

- **Use in game** writes it to `assets/cards/cues/duel.html` in the project folder, where it [replaces](../../docs/guide/overlay.md#overriding-assets) the game's standard look. The next duel uses it, without a restart. Delete the file to get the standard look back. A file that isn't from the lab is only replaced after asking.
- **Download** saves the same file somewhere else, e.g. to keep several looks. **Open a file** continues with an exported one: the choices are stored in its first line. The lab starts with the look the game uses.
- **Standard look** goes back to what the game ships.

The first line also has the version of the replay's data (`DATA_VERSION` in [`duels/replay.py`](src/tg_feature_cards/duels/replay.py)). If the game changes that data later, the Simulators page says that the look needs a new export: open it in the lab and press *Use in game* again. Changes made to an exported file by hand are lost then.

**Changing the lab:** a look is put together from the files in [`lab/look/`](src/tg_feature_cards/lab/look/): the markup `duel.html`, `base.css` for all looks, and one file per choice (`<option>-<choice>.css`). For a new choice, add the file, the value in [`look.py`](src/tg_feature_cards/lab/look.py) and the button in [`page/lab.js`](src/tg_feature_cards/lab/page/lab.js). The game's own `assets/cues/duel.html` is the standard look; `uv run tgame-combat-lab --standard` writes it again after a change (a test checks it).

## Player page

The feature adds **Trading card game** (title: `page_title`) to the [player page](../../docs/guide/player-page.md), at `/f/cards/`, with a tab per topic: `/f/cards/loadout/<character>` (the characters the viewer may play and their loadouts), `/f/cards/inventory` (their cards, characters included, and how many are missing) and `/f/cards/duels` (stats and the latest `duels.page_history` duels). See the [guide](../../docs/guide/player-page.md#what-viewers-see) for what viewers see.

Saving a loadout replaces the character's whole loadout. The server checks it against the same rules as everywhere: the player may play the character, each slot group exists and accepts the kinds put into it (never characters), none of the cards is a [trophy](#restricted-cards), the cards' sizes fit its `amount`, and no card is equipped more often than the player owns it (counted per character: only the active one fights). A loadout that breaks a rule is refused with every reason, and nothing is saved.

API, under `/f/cards/api/` (needs a login; changes need the `X-Tgame` header):

| Route | Body | Answer |
|-------|------|--------|
| `GET /player` | | Everything the page shows: `rarities` (most common first), `cards` the player owns (rarest first, with image URL, kind name, `equipable` (`false` for trophies too), `restriction` (the label of a [restricted card](#restricted-cards), or `null`), `size` (`null` for characters) `action` (of an [action card](#action-cards): `cycle_time` and `conditions`, texts saying when it can be used), `weapon` (stats, weapon type and fire mode) and `character` (`stats` and `slots` of a character card); what the card isn't is `null`), `passive` (`name`, `description`, or `null`), `owned` (card id → copies), `missing` (the enabled collections' cards the player doesn't own but could get, as groups of `kind`, `kind_name`, `rarity` and `count`: which cards they are is never sent), `characters` the player may play (stats, slot groups and `passive`), `active_character`, `loadouts` (per playable character: slot group id → card ids, as the current rules allow), `duels` (`stats`: `wins`, `losses`, `draws`; `history`: the latest duels, latest first, each with `id`, `fought_at`, `character`, `opponent`, `opponent_character`, `result` `win`/`loss`/`draw`, `duration`) |
| `PUT /character` | `{"character": "<id>"}` | The new player data; `422` for an unknown character or one the player doesn't own |
| `PUT /loadout/<character>` | `{"slots": {"<group>": ["<card id>", ...]}}` | The new player data; `422` with `{"detail": ["<problem>", ...]}` (also for a character the player doesn't own); `404` for an unknown character |

Every edit of a loadout stays on the page until *Save*, so a duel never uses a half-finished one.

Code: `player_api.py` (routes), `domain/characters.py` (`loadout_problems`), and in `pages/`:

| File | Contents |
|------|----------|
| `index.html`, `app.js`, `cards.css` | The page and its tabs |
| `tabs/loadout.js` | Loadout tab: the slots, and the picker for the selected row |
| `slots.js`, `slots.css` | The slots of a loadout and the picker, shared with the fighters of [Balancing](#balancing) and [Simulators](#simulators) (`contenders.js`) |
| `tabs/inventory.js`, `tabs/duels.js` | The other tabs |
| `tabs/filters.js` | Search, filters and sorting, shared by the picker and the inventory |
| `tabs/details.js` | One card in full, in a dialog |
| `loadout.js` | Edits as pure functions: the rules the page checks before the server does, and why a card doesn't fit (`placement`) |
| `drag.js` | Drag and drop on Pointer Events, for mouse and touch |
| `card.js`, `card.css` | The [card face](#card-face) and the look of the slots, shared with the admin area |

## Card face

Every card is drawn the same way, on the player page (`pages/card.js`, `pages/card.css`) and in the overlay (`assets/cues/card-detailed.html` with `card-details/`, `card-compact.html` with `card-compact/`, the look of both in `card-style.html`), in one of two variants. Both have a border in the rarity's color; sizes are the same for every kind. Everything else (panel, text, fonts) comes from the shared theme (`--tg-*` variables, see [Overlay → Theme](../../docs/guide/overlay.md#theme)), on the player page through `player.css`, so both places look alike.

| Variant | Rows, top to bottom | Used by |
|---------|---------------------|---------|
| **detailed** | Header (name, taking the free space; slot `size` on the right, none for characters), image, info bar (kind and rarity), details | The details of a card on the player page; overlay pack opening with `reveal.card_variant = "detailed"` |
| **compact** | Image, name; in the overlay also one short line by kind | Player page inventory, picker, loadout slots and the card being dragged (a fixed size by default; the page stretches it over every slot a card of size 2+ covers); overlay pack opening (the default, easier to read on stream than the detailed card) |

On the player page the details have **pages** with tabs directly below the info bar, in this order: *Stats*, *Use* (when an action card can be used), *Passive*, *Info* (the description). For action cards that are no weapon, *Info* comes first: it says what they do. A card only has the pages it has something for; the tabs also show if that is just one, so all cards look alike. A long text scrolls. The overlay's detailed card has no pages, since nobody can click there: it shows the stats with the passive below, and no description for weapons and characters.

A [restricted card](#restricted-cards) has a label on its image on the player page and in the admin area (*Trophy*).

The details depend on the kind:

| Kind | Details |
|------|---------|
| `weapon` | Table: weapon type, fire mode, damage, accuracy, cycle time, reload time, ammo, crit multiplier; the [passive](#passives)'s name and description, if it has one; on the player page also the description. Its [conditions](#action-cards), if it has some |
| `action` | The description, the cycle time and the [conditions](#action-cards); the passive, if it has one |
| `passive`, `consumable` | The description |
| `character`, `boss` | Two tables: stats (health, accuracy, crit chance, action rate) on the left, slot groups and their amounts on the right; the passive, if it has one; on the player page also the description |

The overlay's compact card has one line under the name, in the theme's accent colour, also by kind:

| Kind | Line |
|------|------|
| `weapon` | Damage and weapon type (*12 dmg · revolver*) |
| `action`, `passive`, `consumable` | The kind's name (`texts.kinds`) |
| `character`, `boss` | Health (*100 HP*) |

The card only draws the card: counts (*×2*, *1 of 2 free*), buttons and drag and drop belong to the page around it. To change a kind's details: on the player page its entry in `PAGES` (`card.js`), in the overlay `assets/cues/card-details/<kind>.html` (shared parts: `passivePages` and `Conditions` in `card.js`, `card-passive.html` and `card-conditions.html` next to `card-details/`; the compact line: `assets/cues/card-compact/<kind>.html`). Sizes: `--card-detailed-w/-h` and `--card-compact-w/-h` in `card.css`, `--cards-detailed-w/-h` and `--cards-compact-w/-h` in `card-style.html`.

## Admin area

In the player page's [admin area](../../docs/guide/player-page.md#admin-area), the feature adds five tabs to every player (their names and the columns below are `admin_labels`; if other features have tabs too, `admin_title` is put in front):

- **Overview**: active character, cards owned, duel results.
- **Inventory**: the cards with their copies, editable (character cards included: setting a count gives or takes a character), filters, *Give card*, *Open pack for them*, *Take all cards*.
- **Characters**: the characters the player can play and those whose loadout is still kept, with *Make active* (only for characters they own; a stored choice they no longer own is pointed out) and every loadout, drawn as slots like on the cards page: used and total per slot group, each card as wide as its size.
- **Duels**: the latest `duels.admin_history` duels, to delete.
- **Boss fights**: the latest `boss_fight.admin_history` boss fights they took part in, with the result, when they joined and whether they survived, to delete.

The player list finds every player in `players` by login or display name and gets three columns: cards owned (every copy), duels won and lost. What admins see and can do is described in the guide.

API, under `/f/cards/api/admin/` (admins only; changes need the `X-Tgame` header). Ids in paths are the prefixed ones (`.../cards/western/colt`). Every route answers `404` for a player the feature doesn't know; changes answer with the new player data and are logged with the admin's login.

| Route | Body | Answer / effect |
|-------|------|-----------------|
| `GET /players/<id>` | | `player`, `cards` (the whole catalog rarest first with `owned`, `kind` and `image` URL, then cards owned but no longer in the catalog with `known: false` and both `null`; `size` is the slots a card takes, `null` for characters; `restriction`: the label of a [restricted card](#restricted-cards) or `null`; `obtainable`: whether the player can be given copies), `characters` (every character: `playable`, slot groups and cleaned `loadout`), `active_character` (the one they play), `chosen_character` (the stored choice, `null` if none; differs while they don't own it), `packs`, `stats` (`wins`, `losses`, `draws`), `duels` (latest first: `id`, `fought_at`, `character`, `opponent`, `opponent_character`, `result` `win`/`loss`/`draw`, `duration`), `duels_shown`, `boss_fights` (latest first: `id`, `fought_at`, `boss`, `outcome` `won`/`lost`/`time_up`/`draw` for the viewers, `duration`, `boss_health` at the end, `boss_max_health`, `fighters` (how many), and the player's `character`, `joined_at` (combat seconds) and `health` at the end), `boss_fights_shown` |
| `PUT /players/<id>/cards/<card>` | `{"count": n}` (0–10000) | Owns exactly `n` copies; copies no longer owned are unequipped (the last ones first). A card no longer in the catalog can only be set to 0, and an unobtainable one only be taken away (`422`) |
| `POST /players/<id>/packs/<pack>` | | Rolls the pack and gives the cards like a redemption would (with `auto_equip`), but without cue or chat. Answers `{"cards": [names], "data": ...}` |
| `PUT /players/<id>/character` | `{"character": "<id>"}` | `422` for an unknown character, a trophy, or one the player doesn't own |
| `PUT /players/<id>/loadout/<character>` | `{"slots": {...}}` | Checked like the player page's; `422` with the problems |
| `DELETE /players/<id>/cards` | | Removes every card and loadout and forgets the chosen character; duels and boss fights stay |
| `DELETE /players/<id>/duels/<duel>` | | Forgets one of the player's duels (both players' stats change; burned cards stay used up); `404` if it isn't theirs |
| `DELETE /players/<id>/duels` | | Forgets all of the player's duels |
| `DELETE /players/<id>/boss_fights/<fight>` | | Forgets that the player took part in this boss fight; the others keep theirs, and a fight nobody is left in is deleted (burned cards stay used up); `404` if they didn't take part |
| `DELETE /players/<id>/boss_fights` | | The same for all of the player's boss fights |
| `GET /boss_fight` | | The boss fight now: `boss` (name, `null` if there is no setup that works), `phase` (`none`, `sign_up`, `waiting` for the last duel replays, `fight` or `over`), `paused`, `seconds_left` (`null` if unknown), `boss_health`, `boss_max_health`, `fighters` (`id`, `name`, `character`, `health`, `max_health`; both `null` before the fight), `allies` (the same), `places` |
| `GET /boss_fight/setup` | | Who fights in the next boss fight: `setup` (`null` if none was saved; else `boss`: `character` and `loadout`, `allies`: a list with `name`, `character`, `loadout`), `problems` (why there can't be a fight with it), `max_allies` |
| `PUT /boss_fight/setup` | the `setup` | Saves it; answers like `GET`. `422` with the problems if a card is unknown or doesn't fit. A fight that is open or running stays as it is |
| `POST /boss_fight/<command>` | | `open`, `start`, `pause`, `resume` or `cancel`. Answers like `GET`; `409` with the reason if it isn't possible now |
| `GET /catalog` | | For the balancing/simulator pages: `characters` (characters, then bosses, with their `kind`, slot groups and the `kinds` each accepts), `rarities`, `cards` (the equipable ones, rarest first, with everything the player page shows about a card), `all_cards` (every card), `packs`, `default_runs`, `max_duels`, `max_per_side` |
| `POST /balance` | `{"contenders": [{"name", "character", "loadout": {group: [ids]}}, ...], "runs": n, "seed": s}` (2–20 contenders; `seed` optional) | `names`, `runs`, `seed`, `matchups[i][j]` (row against column: `wins`, `losses`, `draws`, `win_rate`, `average_duration`; `null` on the diagonal), `overall` per contender. `422` with the reason if a loadout breaks a rule (nobody has to own the cards) or it would be more than `balancing.max_duels` duels |
| `POST /simulate/pack` | `{"pack": id, "viewer": name, "cards": [ids]}` (`viewer` default `"Preview"`; `cards` empty/omitted: roll from the pack) | Plays the `pack_opened` overlay cue and returns `{"pack", "viewer", "cards"}` (names). No inventory change, no redemption. `404` unknown pack, `422` unknown card ids |
| `POST /simulate/duel` | `{"sides": [[fighters], [fighters]], "seed": n, "replay": {...}}` (`seed` and `replay` optional; a fighter is `{"name", "character", "loadout": {group: [ids]}}` like in `/balance`, names must differ; `replay` like `[settings.duels.replay]`, only for this replay) | Simulates one fight and enqueues the `duel` overlay replay (silent: no chat, no duel record, no burn). Returns `{"seed", "winners", "duration"}` (`winners`: names, empty for a draw). `409` when the replay arena is full, `422` for a bad loadout, side or replay setting |
| `GET /simulate/fighters?count=n` | | `n` random fighters: `character` and a `loadout` for it |
| `GET /simulate/replay` | | `replay` (the saved `[settings.duels.replay]`; what runs, if no manager answers), `json_schema`, to build the form from, and `data_version`, which an exported [look](#combat-lab) has to match |
| `PUT /simulate/replay` | the replay settings | Saves them through the manager; real duels use them after a restart. `409` if they can't be saved (e.g. set in a `.local.toml` file), `503` while no manager runs |

The [Card catalog page](#card-catalog-editor) works on the collection files, so its routes exist even while nothing is enabled:

| Route | Body | Answer / effect |
|-------|------|-----------------|
| `GET /collections` | | `collections` (every folder with a `collection.toml`: `id`, `name`, `author`, `license`, `version`, `enabled`, `cards` and `packs` (counts), `restart_needed`, `error` if the file is invalid) and `set_up` (whether the running system has cards to play with) |
| `POST /collections` | `{"id": "<id>", "name": "..."}` | Creates a collection from `new_collection` and adds it to `collections` through the manager. `409` if it exists or the settings can't be saved, `503` while no manager runs |
| `GET /collections/<id>` | | `collection` (as in the file), `versions` (of its parts, for saving them: `cards` and `packs` by id, `rarities`, `details`), `error`, `enabled`, `usage` (what disabling it affects: `owned` copies, `used_by`, `needed` if nobody could play without it), `kind_names`, `owned` (card id without prefix → copies all players own), `assets` (URL that images are relative to), `restriction_names` (the labels of [restricted cards](#restricted-cards)), `condition_texts` (`texts.conditions`), `default_images` (kind → URL for cards without one), `images` (paths of those there), `image_types`, `rule_options` (the `triggers`, `stats`, `targets` and `preferences` rules can name; `own_attacks` and `blockable`: triggers with special rules; `of_any_action`: the stats that count for action cards that are no weapon), `folder`, `restart_needed` (the file, or whether it is enabled, differs from what runs) |
| `PUT /collections/<id>/cards/<card>`, `PUT /collections/<id>/packs/<pack>` | `{"item": {...}, "version": "<from GET>"}`, `version` `null` to create it | Saves one card or pack; its `id` can't be changed afterwards. All saves of a part answer `outcome` (`saved`, `invalid`, `stale`: somebody else changed this part), `message` and `problems` (each `path` inside the part, e.g. `["stats", "accuracy"]`, or empty if it concerns something else too, and `message`). The whole collection is checked each time, also against the settings, e.g. whether a reward opens a deleted pack |
| `DELETE /collections/<id>/cards/<card>?version=<v>`, `.../packs/<pack>?version=<v>` | | Deletes one, answers the same |
| `PUT /collections/<id>/rarities` | `{"item": {"rarities", "weapon_types", "fire_modes"}, "version"}` | Saves the three lists |
| `PUT /collections/<id>/details` | `{"item": {"name", "author", "license", "description", "version"}, "version"}` | Saves name and credits |
| `GET /collections/<id>/rewards` | | `packs` (of the saved collection: `id` with prefix, `name`, `reward` (`title`, `cost`, `prompt`, `cooldown_seconds`, `background_color`) or `null`, `suggested` reward, `others`: what else opens it), `version` (of the config file), `locked` (set in a `.local.toml` file or environment variable), `restart_needed`, `title_limit` and `prompt_limit` (characters Twitch allows). `409` while the collection or the saved settings are invalid, `503` while no manager runs |
| `PUT /collections/<id>/rewards` | `{"rewards": {"<pack id>": {...} or null}, "version": "<from GET>"}` | Sets or removes the rewards of the given packs through the manager; all other triggers stay. Answers `outcome` (`saved`, `invalid`, `stale`), `message`, `problems` (each `path` is the pack id and the field). `404` for an unknown pack, `409` / `503` as above |
| `PUT /collections/<id>/enabled` | `{"enabled": true}` | Changes `collections` through the manager. `409` if the settings can't be saved, `503` while no manager runs |
| `DELETE /collections/<id>` | | Disables it and moves its folder; `folder`: where to |
| `POST /collections/<id>/images?name=<file name>` | the image | Stores it under `images/`, never over another one; answers `image` (the path) and `images`. `413` / `422` if it is too big or not an allowed image |
| `GET /collections/<id>/export/check` | | `warnings`: what the file will lack |
| `GET /collections/<id>/export` | | The zip file |
| `POST /import/preview?id=<id>` | the zip file | What is in it, `problems`, and, if the collection `exists`, its `version` and the `changes` (`added`, `changed`, `removed` cards with `owned`). `id` empty: the one in the file. `422` with the reason if the file is refused |
| `POST /import?id=<id>&expected=<version>&enable=true` | the same file | Installs it. `expected` is the preview's `version` (empty: nothing is there), else `409`. Answers `id`, `enabled`, `replaced` (where the old folder is now) |

Code: `admin/` (routes of the player tabs, Boss fight, Balancing and Simulators), `collections/` (`api.py`, `editing.py`, `rewards_api.py` and `sharing_api.py`: routes; `rewards.py`: triggers seen per pack; `sharing.py`: the file format and its checks), `store/` (`players.py`: `find_players`, `reset_cards`; `cards.py`: `set_card_count`, `owned_totals`; `duels.py`: `duels_of`, `delete_duels`; `boss_fights.py`: `boss_fights_of`, `delete_boss_fights`), `domain/balance.py` (the simulation), `pages/player/` (one module per tab; `data.js`: what they share), `pages/boss_fight.js`, `pages/balance.js` and `pages/simulators.js` with `pages/contenders.js` (the fighters), and `pages/catalog.js` with `pages/catalog/` (one module per page; `rules.js`: the rule builder, `saving.js`: drafts and saving), `pages/admin-tools.css`.

### Boss fight page

The admin area's **Boss fight** page (title `boss_fight_title`) shows the current [boss fight](#boss-fights), controls it, and sets up the next one. It has the phase, the time left, the boss's health, and everybody who takes part, viewers and allies, with their character and health, refreshed every second.

| Button | When | What it does |
|--------|------|--------------|
| *Open sign-up* | No boss fight, and there is a boss | Saves the setup if you changed it, then opens like the action [`open_boss_fight`](#cardsopen_boss_fight) |
| *Start now* | Sign-up, once somebody has joined | Ends the sign-up. If duel replays are still playing, the fight waits for them. Goes on if it was paused |
| *Pause*, *Continue* | Until the end | Stops the time, and lets it go on. The overlay shows `overlay.texts.paused` |
| *Cancel fight* | Until the end | Asks first, then ends it without a result: points back, no consumables used up |

They take effect within `step_ms`. After the end or a cancellation, the page says *Over* until the overlay has shown it (`overlay.outro_ms`); then the next one can be opened.

**Who fights** is below. Choose the boss among the `boss` cards of the enabled collections, and fill its slots as described in [Editing a fighter](#editing-a-fighter). *Add an ally* puts a random fighter on the viewers' side, to be named and changed like the boss. All cards can be used, also [unobtainable ones](#restricted-cards).

*Save* keeps the setup in the [database](#data), for every fight until you change it, also for one opened by the action. It needs no restart. While a fight is going on, you can set up the next one. If a card of the saved setup is gone (its collection was disabled, or the card doesn't fit any more), the page says so and has left it out: check the setup and save it again. Until then, no boss fight can be opened.

### Balancing

The admin area's **Balancing** page (title `balancing_title`) answers "is this card too strong?": build two or more loadouts (a character and the cards in its [slots](#editing-a-fighter)), or add a player's current loadout by searching for them. *Simulate* runs `n` duels for every pair with the current catalog and `combat` rules, and shows a win-rate matrix (row against column, green at 60 % and above, red at 40 % and below; hover for wins, losses, draws and the average length) plus each loadout's overall win rate.

Sides alternate between duels, so the engine's side order can't skew the result, and duel `k` uses the seed `seed + k`: the same loadouts and seed always give the same numbers. Leave the seed empty for a random one (shown with the result). The loadouts are kept in the browser. The same simulation is behind [`tgame-duel`](#dev-command-tgame-duel).

#### Editing a fighter

The loadouts here and the fighters of the [duel simulator](#simulators) are edited the same way. Every slot group shows how many slots are used and how many there are (*2 / 3*); a card is as wide as the slots it takes, and free slots are marked *empty*. Selecting a group opens the cards for it below the fighter, one group at a time on the page; *Done* or selecting it again closes them. From there it works like the player page's *Loadout* tab: *Equip*, a click or drag and drop, *Replace…* when the group is full, and *‹*, *×* and *›* to reorder and remove. Cards that don't fit are listed with the reason.

Nobody has to own the cards, so a card can be used any number of times. Cards can't be dragged to another fighter. Choosing another character keeps the cards: each stays in its group if it can, else it goes into the first one with room, and cards that fit nowhere are dropped. Loadouts kept in the browser go through the same when the page opens, so cards and slots that no longer exist disappear.

### Simulators

The admin area's **Simulators** page (title `simulators_title`) previews overlay cues without touching player data. Each simulator is a tab with an address of its own (`.../simulators/pack`, `.../simulators/duel`); what was entered stays when switching:

- **Pack opening**: pick a pack and either roll it with its real odds or choose exact cards to show, set the viewer name, then play the `pack_opened` cue on the overlay. Nothing is saved and no cards are given to anyone.
- **Duel replay**: set up the left and the right side, then simulate one real fight and play its `duel` replay on the overlay (with a `seed`, always the same fight). No duel is recorded, no consumables are consumed, and no chat message is sent. The preview goes into the same replay queue as real duels, so it doesn't overlap them; if the arena is full, the page shows an error.
  - **Fighters**: each side has 1 to `simulators.max_per_side` fighters, each with a name, a character and its cards in slots (see [Editing a fighter](#editing-a-fighter)). *Add fighter* adds an empty one, *Add random fighter* one with random cards, *Add a player* a player's current loadout, in the same slots; *Remove* takes one away. The sides are kept in the browser.
  - **Randomize** gives one fighter, a side or everyone another character with random cards that fit: at least one, up to as many as there is room for, starting with one to attack with. Names stay.
  - **Replay settings** opens a form with everything in `[settings.duels.replay]` (what it looks like is designed in the [combat lab](#combat-lab)). *Play on overlay* uses the form's values for this replay only. *Save for real duels* writes them to the config file through the manager (`tgame run` or `tgame dev`); real duels use them after a **system restart**.

### Card catalog editor

The admin area's **Card catalog** page (title `catalog_title`) creates and edits [collections](#collections). It lists them with their number of cards and packs and their state; below are **New collection** and **Import a collection**. Each collection, card and pack has a page of its own, so reload, Back and bookmarks work. A collection has four tabs:

- **Cards** (weapons, other action cards, passives and consumables, characters, bosses): a list to search, filter by kind and rarity, and sort. *New* creates a card, a name opens one, with *Duplicate* and *Delete*. Next to the form, the card is shown as players see it, updated as you type. *Players can* [restricts](#restricted-cards) the card. Action cards have their cycle time and the conditions for [when they are ready](#action-cards) (an empty field: no condition), weapons also a damage-per-second estimate, characters and bosses their threat and whom they [prefer to attack](#targets), and a table of their slot groups (name, number, accepted kinds; the order is the order auto-equip fills them). A card's image is chosen from the collection's or uploaded.
- **Packs**: the list shows what opens each pack. A pack's page has the numbers of cards and the rarities with their weights and the resulting chances, which cards it contains, and its **reward**.
- **Rarities & types**: rarities with name, color, order and what [players can](#restricted-cards) do with their cards, and the weapon types and fire modes, each with the number of cards using it.
- **Details**: name and credits, and what concerns the whole collection: **Enable** / **Disable**, **Export** and **Remove collection** (see [Sharing collections](#sharing-collections)). Disabling and removing first say what is affected: copies players own, rewards, default character, starter cards.

**The rule builder** edits what a card does by itself: *When* (trigger) *with* (weapons) → (effect). A rule can have several effects, a card several rules. For an action card that is no weapon, *When it is used* has the same effects without a trigger. It writes the [rules](#rules) described above and offers only what works together, e.g. blocking only before a hit lands, and healing and damage only once the fight runs. Under *More* are a limit per fight, named stacks, and for an action card's passive whether it concerns the fighter's (other) weapons too. Changing the trigger drops what no longer fits it.

**Saving**: every page has its own *Save* and asks before unsaved changes are lost. The server checks the whole collection each time and says what is wrong; nothing is written then. If somebody else changed the same card meanwhile, you are told instead of overwriting it; different cards don't get in each other's way. If several parts of a `collection.toml` edited by hand are broken, fix them in the file: the page can only save a part once the rest is valid. Comments in the file are lost. Uploaded images are stored in the folder at once; one no card uses does no harm and isn't exported. You can also put images into the folder yourself. Changes are used **after a system restart** (the page says so while the file differs from what runs).

**Ids** of cards, packs, rarities and slot groups are made from the name (a card's or pack's can be typed instead) and are fixed once saved, since players' copies, loadouts and rewards refer to them. Deleting a card that players own keeps their copies in the database, but they are ignored (see [Data](#data)); the page warns first.

**A pack's reward** is a channel point reward with a title, cost, description, cooldown and color, suggested by `new_reward`. It belongs to your channel, not to the collection, so it has **its own *Save reward***: it writes the `open_pack` triggers to `config/features/cards.toml` through the manager. Two rewards can't have the same title. Chat commands and further rewards that open the pack are named, but edited in the manager. A pack that still has a reward can't be deleted: switch *Redeemable* off and save the reward first (no restart needed in between).

## Settings

`[settings]` in `config/features/cards.toml`:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `collections` | list of collection ids | `[]` | The enabled [collections](#collections), folders in `data/cards/collections/`. The first one's name and color count for a rarity several define |
| `default_character` | id of a character card, or omit | the first character of the enabled collections that isn't [restricted](#restricted-cards) | Every player can play it without owning it; the character of players who haven't chosen one. E.g. `"western/drifter"` |
| `new_collection` | table | Common, Uncommon, Rare, Epic and the types `rifle`, `revolver`, `pistol`, `shotgun`, `arrow`, `melee`; `single`, `double`, `triple` | The `rarities`, `weapon_types` and `fire_modes` a collection created on the Card catalog page starts with |
| `new_reward` | table | `title = "Open {pack}"`, `cost = 300`, `prompt = ""` | The reward the Card catalog page suggests when a pack becomes redeemable. `{pack}` is the pack's name; a title is cut to 45 characters |
| `collection_limits` | table | see below | How big imported collections and uploaded images may be |
| `auto_equip` | boolean | `true` | Put new equipable cards into free matching slots (see [above](#loadouts-and-auto-equip)) |
| `starter_cards` | table: card id → count | `{}` | Cards new players get once, the first time the system sees them (added to the inventory, and auto-equipped like a pack when `auto_equip` is on). Character cards may be listed too: the player can then play that character. Example: `{ "western/colt" = 1 }` (the quotes are needed because of the `/`) |
| `player_page_url` | text (URL) or omit | none (use the player page address from `config/web.toml`) | Link the `show_inventory` command posts in chat. Set it only to override the address built from `config/web.toml` (e.g. a custom/public URL). |
| `combat` | table | see below | Rules for every fight |
| `duels` | table | see below | Challenges, the replay queue and speed, duel texts |
| `boss_fight` | table | see below | Sign-up, limits and texts of [boss fights](#boss-fights) |
| `reveal` | table | see below | How the overlay shows an opened pack |
| `images` | table | see below | Default images for cards, characters and packs without their own |
| `texts` | table | see below | Chat replies and the names of card kinds |
| `page_title` | text | `"Trading card game"` | Name of this feature's page on the [player page](#player-page) |
| `admin_title` | text | `"Cards"` | Names this feature in the [admin area](#admin-area) where several features have tabs for a player |
| `admin_labels` | table | see below | Names of the [player tabs and columns](#admin-area) in the admin area |
| `catalog_title` | text | `"Card catalog"` | Name of the admin area's [catalog editor](#card-catalog-editor) |
| `setup_title` | text | `"Trading card game"` | What the [guided setup](#before-anyone-can-play) is for. The manager and the admin area show it as *Setup: Trading card game* |
| `balancing_title` | text | `"Balancing"` | Name of the admin area's [balancing page](#balancing) |
| `boss_fight_title` | text | `"Boss fight"` | Name of the admin area's page that controls the [boss fight](#boss-fight-page) |
| `simulators_title` | text | `"Simulators"` | Name of the admin area's [overlay simulators](#simulators) page |
| `balancing` | table | see below | Limits of the [balancing page](#balancing) |
| `simulators` | table | see below | Limits of the [Simulators](#simulators) page |

`[settings.collection_limits]`, for [imports](#sharing-collections) and uploaded images:

| Key | Default | Meaning |
|-----|---------|---------|
| `max_packed_mb` | `50` | Size of an imported file |
| `max_unpacked_mb` | `200` | Size of everything in it, or of a collection's images together |
| `max_file_mb` | `10` | Size of one image (or of the `collection.toml`) |
| `max_files` | `1000` | Images in a collection |
| `max_pack_cards` | `100` | Cards one opening of an imported pack may give |
| `preview_images` | `12` | Images shown before importing |

`[settings.combat]`:

| Key | Default | Meaning |
|-----|---------|---------|
| `time_limit` | `60` | Seconds of combat time. A fight still running then ends |
| `time_limit_winner` | not set | Who wins at the time limit: `0` (the first side, in a duel the challenger) or `1` (the second side). Not set: a draw |
| `min_action_rate` | `0.1` | Shortest wait between two actions in seconds, whatever cards do to the action rate |

`[settings.admin_labels]`:

| Key | Default | Meaning |
|-----|---------|---------|
| `overview_tab` | `"Overview"` | Tab with the player's numbers |
| `inventory_tab` | `"Inventory"` | Tab with their cards |
| `characters_tab` | `"Characters"` | Tab with their characters and loadouts |
| `duels_tab` | `"Duels"` | Tab with their duels |
| `boss_fights_tab` | `"Boss fights"` | Tab with their boss fights |
| `owned_column` | `"Cards"` | Column of the player list: cards owned |
| `wins_column` | `"Won"` | Column of the player list: duels won |
| `losses_column` | `"Lost"` | Column of the player list: duels lost |

`[settings.balancing]`:

| Key | Default | Meaning |
|-----|---------|---------|
| `default_runs` | `200` | Duels per pair the balancing page suggests |
| `max_duels` | `50000` | Most duels one simulation may run (pairs times runs). The engine does about 4000 per second |

`[settings.simulators]`:

| Key | Default | Meaning |
|-----|---------|---------|
| `max_per_side` | `5` | Most fighters on one side of a test duel on the [Simulators](#simulators) page. The more there are, the smaller the overlay shows them |

`[settings.duels]`:

| Key | Default | Meaning |
|-----|---------|---------|
| `challenge_timeout` | `60` | Seconds a challenge waits for `!accept` or a match (at least 5). A reward's points are refunded then |
| `cooldown` | `60` | Seconds a viewer waits between two challenges. Being matched is always possible |
| `max_waiting` | `3` | Replays that may wait while one plays; accepting more is refused |
| `leaderboard_size` | `5` | Players listed by `!leaderboard` (1–20) |
| `page_history` | `10` | Latest duels a viewer sees on their [cards page](#player-page) (0–100; 0: only the stats) |
| `admin_history` | `50` | Latest duels of a player the [admin area](#admin-area) lists (1–1000) |
| `replay` | see below | Replay speed, timing and texts |
| `texts` | see below | Chat texts of duels |

`[settings.duels.replay]`:

| Key | Default | Meaning |
|-----|---------|---------|
| `speed` | `1.0` | Combat seconds per real second: `1` = real time, `2` = twice as fast |
| `max_seconds` | not set | If set, longer fights are sped up so the fight part of the replay takes at most this many seconds |
| `intro_ms` | `1500` | Shown before the fight starts |
| `outro_ms` | `4000` | Shown after the fight (the winner) |
| `usual_rate` | `"card"` | The action rate is green or red if it is faster or slower than usual. Usual is what the character `"card"` says, or the `"lasting"` rate: with passives, but without temporary effects |
| `busy_below_ms` | `500` | Progress that starts over again and again faster than this stays full and shimmers instead of flickering. In real time, so after the replay speed. `0`: never |
| `card_ms` | `800` | How long a flashing card is shown |
| `texts` | see below | Texts in the overlay |

What it looks like isn't a setting: see [Combat lab](#combat-lab).

`[settings.duels.replay.texts]`: `hit` (`"-{damage}"`, the number over a fighter who takes damage), `heal` (`"+{amount}"`, over one who is healed), `win` (`"{winner} wins!"`), `win_together` (`"{winners} win!"`, if the winning side has several fighters), `draw` (`"Draw!"`).

`[settings.duels.texts]`, chat texts. `{placeholders}` are filled in; an unknown one fails at startup.

| Key | Placeholders | When |
|-----|--------------|------|
| `challenge` | `{challenger}`, `{target}`, `{timeout}` | A named challenge |
| `open_challenge` | `{challenger}`, `{timeout}` | An open challenge |
| `unknown_player` | `{viewer}`, `{target}` | The named viewer never played |
| `self_challenge` | `{viewer}` | A viewer named themselves |
| `no_weapon` | `{viewer}`, `{player}` (who lacks the weapon) | Challenger or accepter has nothing equipped to attack with |
| `cooldown` | `{viewer}`, `{seconds}` | Still in the cooldown |
| `nothing_to_accept` | `{viewer}` | `!accept` / `!decline` without a challenge |
| `declined` | `{challenger}`, `{target}` | A challenge was declined |
| `busy` | `{viewer}` | The arena is full (`max_waiting`) |
| `paused` | `{viewer}` | A viewer asked for a duel just when a boss fight opened |
| `starting` | `{a}`, `{b}` | A replay starts in the overlay |
| `won` | `{winner}`, `{loser}`, `{burned}` | The replay ended with a winner |
| `draw` | `{a}`, `{b}`, `{burned}` | The replay ended in a draw |
| `burned` | `{player}`, `{cards}` | Appended as `{burned}` per player who used up consumables |
| `stats` | `{player}`, `{wins}`, `{losses}`, `{draws}` | `!duelstats` |
| `leaderboard` | `{entries}` | `!leaderboard` |
| `leaderboard_entry` | `{rank}`, `{player}`, `{wins}`, `{losses}`, `{draws}` | One entry of it |
| `leaderboard_empty` | | No duels yet |

The defaults are in [`duels/settings.py`](src/tg_feature_cards/duels/settings.py) (class `DuelTexts`).

`[settings.boss_fight]` (who fights is set up on the [Boss fight page](#boss-fight-page)):

| Key | Default | Meaning |
|-----|---------|---------|
| `sign_up_seconds` | `60` | How long viewers can sign up before the fight starts. It starts later if duel replays are still playing |
| `time_limit` | `300` | Seconds the fight may take. If the boss is still alive then, it has won. Replaces `time_limit` and `time_limit_winner` of `[settings.combat]`; `min_action_rate` applies as everywhere |
| `max_fighters` | `30` | Most viewers in one fight, those who died included |
| `max_allies` | `3` | Most allies the streamer can add. A saved setup with more has to be changed first |
| `step_ms` | `200` | How often the running fight is brought up to the current time, in milliseconds (20–1000). It doesn't change the fight, only how soon its events are known. Keep it below the `buffer_ms` of the [live cue](#cardsboss_fight), or the overlay shows them late |
| `admin_history` | `50` | Latest boss fights of a player the [admin area](#admin-area) lists (1–1000) |
| `overlay` | see below | What the overlay shows |
| `texts` | see below | Chat texts of boss fights |

`[settings.boss_fight.overlay]`:

| Key | Default | Meaning |
|-----|---------|---------|
| `detailed_fighters` | `10` | How many fighters are shown with picture and health in numbers. The others are compact: name and health bar |
| `outro_ms` | `6000` | How long the result is shown, in milliseconds (at most `14000`: the overlay removes every live cue 15 seconds after its end) |
| `texts` | see below | Texts in the overlay |

`[settings.boss_fight.overlay.texts]`. All get `{boss}`, except `fighters` and `ally`:

| Key | When |
|-----|------|
| `sign_up` | During the sign-up |
| `waiting` | The sign-up time is over, but duel replays are still playing |
| `fight` | During the fight |
| `paused` | While it is paused, instead of the one for the phase |
| `fighters` | Always, next to the headline: `{fighters}` (how many viewers) and `{places}` (`max_fighters`) |
| `ally` | Before the names of allies |
| `won`, `lost`, `time_up`, `draw` | The result, as for the chat texts below |
| `nobody` | Nobody can fight |
| `cancelled` | An admin cancelled the fight, or it failed because of an error |

`[settings.boss_fight.texts]`, chat texts. `{placeholders}` are filled in; an unknown one fails at startup.

| Key | Placeholders | When |
|-----|--------------|------|
| `sign_up` | `{boss}`, `{seconds}` | The sign-up opens |
| `nobody` | `{boss}` | The sign-up is over and nobody can fight |
| `waiting_for_duels` | `{boss}` | The sign-up time is over, but duel replays are still playing |
| `started` | `{boss}`, `{fighters}` (how many) | The fight starts |
| `won` | `{boss}`, `{survivors}` (names), `{fighters}` | The boss is dead |
| `lost` | `{boss}`, `{fighters}` | All viewers are dead |
| `time_up` | `{boss}`, `{fighters}` | The boss is alive after `time_limit` |
| `draw` | `{boss}`, `{fighters}` | The boss and the last fighters died together |
| `cancelled` | `{boss}` | An admin cancelled the fight, or it failed because of an error; everybody is refunded |
| `no_fight` | `{viewer}` | Joining when there is no fight any more |
| `already_joined` | `{viewer}` | Joining twice |
| `full` | `{viewer}` | `max_fighters` take part |
| `no_weapon` | `{viewer}` | Joining, or starting, without an action card equipped |

The defaults are in [`bosses/settings.py`](src/tg_feature_cards/bosses/settings.py) (classes `BossFightTexts` and `BossFightOverlayTexts`).

`[settings.reveal]`:

| Key | Default | Meaning |
|-----|---------|---------|
| `cards_per_page` | `6` | Cards shown at once. Packs with more cards show them in pages, one after another |
| `page_ms` | `6000` | How long each page is shown, in milliseconds. The cue lasts `page_ms` × number of pages |
| `card_variant` | `"compact"` | [Card face](#card-face) the cue draws: `"compact"` (image, name, one line) or `"detailed"` (header, image, info bar, details) |

`[settings.images]`, paths relative to the assets folder: `weapon` (`"images/weapon.svg"`), `action` (`"images/action.svg"`), `passive` (`"images/passive.svg"`), `consumable` (`"images/consumable.svg"`), `character` (`"images/character.svg"`, for character cards and the duel replay), `boss` (`"images/boss.svg"`) and `pack` (`"images/pack.svg"`).

`[settings.texts]`. `{placeholders}` are filled in; an unknown placeholder fails at startup.

| Key | Default | Placeholders |
|-----|---------|--------------|
| `player_page` | `"{viewer}, manage your cards here: {url}"` | `{viewer}`, `{url}` (the player page address) |
| `not_set_up` | `"The card game isn't set up yet."` | none (the answer to everything while there are [no cards](#before-anyone-can-play)) |
| `player_page_unavailable` | `"{viewer}, the player page is not running right now."` | `{viewer}` (used when no player page URL is available) |
| `separator` | `", "` | Between cards |
| `loadout` | `"{viewer} plays {character}: {slots}"` | `{viewer}`, `{character}`, `{slots}` (the joined slot groups) |
| `slot` | `"{slot}: {cards}"` | One slot group: `{slot}` (its name), `{cards}` |
| `slot_separator` | `" \| "` | Between slot groups |
| `empty_slot` | `"-"` | Shown for a slot group without cards |
| `kinds` | `weapon = "Weapon"`, `action = "Action"`, `passive = "Passive"`, `consumable = "Consumable"`, `character = "Character"`, `boss = "Boss"` | Names of the card kinds, in texts and the overlay |
| `conditions` | `health_below = "Below {percent}% health"`, `max_uses = "At most {uses}x per fight"`, `initial_cooldown = "Ready after {seconds}s"` | When an [action card](#action-cards) can be used, on its card face. Each has the placeholder of its default |
| `restrictions` | `trophy = "Trophy"`, `unobtainable = "Unobtainable"` | Labels on [restricted cards](#restricted-cards) |

## Cues

### `cards.pack_opened`

Shown when a pack is opened: a header ("Alice opened the Starter Pack!") and all cards at once in a grid of up to three per row, each flipping in one after another with a frame and glow in its rarity's color. The cards are drawn in the [card face](#card-face) variant `card_variant` (compact by default). If the pack has more than `cards_per_page` cards, the grid shows them in pages, each for `page_ms`.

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

The cue is markup in [`assets/cues/pack_opened.html`](src/tg_feature_cards/assets/cues/pack_opened.html) and look and animation in [`pack_opened-style.html`](src/tg_feature_cards/assets/cues/pack_opened-style.html) (included by it; no placeholders, the timing arrives as CSS variables on the root element). To customize either, copy it to `assets/cards/cues/` in the project folder and edit the copy; see [Overlay → Overriding assets](../../docs/guide/overlay.md#overriding-assets). The [card face](#card-face) itself lives in [`assets/cues/card-compact.html`](src/tg_feature_cards/assets/cues/card-compact.html) and [`card-detailed.html`](src/tg_feature_cards/assets/cues/card-detailed.html), its look in [`card-style.html`](src/tg_feature_cards/assets/cues/card-style.html) and the parts per kind in [`card-compact/`](src/tg_feature_cards/assets/cues/card-compact/) and [`card-details/`](src/tg_feature_cards/assets/cues/card-details/) (all included by the cue); each can be overridden the same way. The default images can be replaced the same way, e.g. `assets/cards/images/weapon.svg`.

### `cards.duel`

Replays a duel: both fighters with name, image, health bar, their next action, their action cards and passives, in the look made with the [combat lab](#combat-lab). In the standard look, a shot is a short bright streak to the target and a melee attack a slash on it; a miss is grey and goes past. Hits are greyish yellow, critical hits bigger and red, and damage numbers are the only text over a fighter. A blocked hit shows a shield, a fighter saved by a card lights up green, a dead one turns grey. At the start the box unfolds, the fighters step in and their health fills up. At the end the winner grows and glows, everyone else fades, and the result ("Bob wins!") appears. All of it is pure CSS: the fight is known in advance, so every change has its own time, used as an `animation-delay`.

Sizes are made for a 1920x1080 browser source and scale to others.

| Config (`[cues.duel]`) | Default |
|------------------------|---------|
| `template` | `"cues/duel.html"` |
| `duration_ms` | `30000`, but replaced when the cue is played: `intro_ms` + the fight at replay speed + `outro_ms` |

Template data:

| Placeholder | Value |
|-------------|-------|
| `{{ intro_ms }}`, `{{ combat_ms }}`, `{{ end_ms }}`, `{{ outro_ms }}` | Timing: the fight runs from `intro_ms` to `end_ms` |
| `{{ result }}` | `replay.texts.win`, `win_together` or `draw` |
| `{{ card_ms }}` | How long a flashing card is shown |
| `{{ rows }}` | Fighters on the larger side (1 in a duel) |
| `{{#each fighters}}` | Side 0 first, see below |
| `{{#each attacks}}` | `{{ at_ms }}`, `{{ outcome }}` (`miss`, `blocked`, `hit` or `crit`), `{{ weapon_type }}`, `{{ side }}` (the attacker's), `{{ offset }}` and `{{ target_offset }}` (where attacker and target stand), `{{ fighter_image }}` and `{{ weapon_image }}` (the attacker's) |
| `{{ $assets }}` | Asset folder URL |

Per fighter:

| Placeholder | Value |
|-------------|-------|
| `{{ name }}`, `{{ character }}`, `{{ image }}`, `{{ max_health }}` | `character` is its name |
| `{{ side }}`, `{{ offset }}` | `0` or `1`, and the place in the side's column, counted from its middle: `0` alone, `-0.5` and `0.5` for two |
| `{{ won }}`, `{{ died }}`, `{{ died_ms }}` | `true`/`false`, and when they died (the end of the fight if they didn't) |
| `{{#each health}}` | The health after each change: `{{ at_ms }}`, `{{ pct }}`, `{{ value }}` |
| `{{#each numbers}}` | Damage and healing: `{{ at_ms }}`, `{{ text }}`, `{{ crit }}`, `{{ heal }}` |
| `{{#each effects}}` | `{{ at_ms }}`, `{{ effect }}`: `blocked` or `saved` (a card set the health) |
| `{{#each waits}}` | Waiting for the next action, a *progress* (below) with `{{ pace }}`: `usual`, `faster` or `slower` |
| `{{#each actions}}` | `{{ at_ms }}`, `{{ action }}`: `attack`, `use` (an action card that is no weapon), or `idle` if no card was ready |
| `{{#each action_cards}}` | Weapons included: `{{ name }}`, `{{ kind }}`, `{{ image }}`, `{{ color }}` (of the rarity), `{{#each uses}}` (`{{ at_ms }}`), `{{#each cycling}}` and `{{#each reloading}}` (*progress*), `{{#each used_up}}` (`{{ at_ms }}` of its last use, if it has `max_uses`) |
| `{{#each passives}}` | Passive cards and consumables: the same first four, `{{#each uses}}` and `{{#each burned}}` (`{{ at_ms }}` when a consumable is used up) |
| `{{#each flashes}}` | Every used card: the same four, `{{ at_ms }}`, `{{ label }}` (the card's name, or that of its passive if it was this that fired) and `{{ lane }}`: `0` for used action cards, `1` and up for rules that fired, so that ones shown at the same time get different places |

A *progress* fills from `{{ at_ms }}` for `{{ dur_ms }}`, up to `{{ fill }}` (`1`, or less if the fight or the fighter's life ends on the way). With `{{ busy }}` = `true` it stands for several refills too fast to follow (`busy_below_ms`).

The template is one file, [`assets/cues/duel.html`](src/tg_feature_cards/assets/cues/duel.html), with style and markup. Make your own with the [combat lab](#combat-lab), or write one by hand and put it at `assets/cards/cues/duel.html`. Character images go to `assets/cards/images/`.

### `cards.boss_fight`

A [live cue](../../docs/guide/overlay.md#live-cues): shows a [boss fight](#boss-fights) from the opening of the sign-up to its result. The boss is on the left. Next to it are the first `detailed_fighters` who joined, with picture and health; everybody else is below them with name and health bar. Allies are above the viewers, always with picture, an outline and the label `ally`. If a detailed fighter dies, a living one gets the place after a moment. A shot flies from the attacker to the target (grey if it misses or is blocked, red if critical), and damage and healing appear as numbers over the boss and the detailed fighters. Damage within a short time is added up to one number. The name of an action card that is no weapon appears for a moment at the fighter who uses it: above the boss, below the others. Who is dead turns grey. In the corner, the time left: until the fight starts, then until the time limit.

Sizes are made for a 1920x1080 browser source and scale to others. It stays readable with 100 fighters, but takes up more of the screen the more there are.

| Config (`[live_cues.boss_fight]`) | Default |
|-----------------------------------|---------|
| `script` | `"cues/boss_fight.js"` |
| `buffer_ms` | `500`; keep it above `step_ms` |

The state:

| Key | Value |
|-----|-------|
| `phase` | `sign_up`, `waiting` (for the last duel replays), `fight` or `over` |
| `outcome` | Only when `over`: `won`, `lost`, `time_up`, `draw`, `nobody` or `cancelled` |
| `headline`, `count` | Texts from `[settings.boss_fight.overlay.texts]`, filled in |
| `time` | When the state was like this. All times are seconds on the cue's `clock`, which starts with the sign-up |
| `paused` | Whether the time stands still. The `clock` does too |
| `until` | When the phase ends. Missing if nobody knows, and when `over` |
| `boss` | A fighter, see below |
| `fighters` | Key → fighter, in the order they joined. A key stays the same during the fight; it is no name to show |
| `allies`, `ally_label` | Key (`ally:1`, ...) → fighter, for the allies, and the label for them |
| `detailed_fighters`, `outro_ms` | From the settings |

A fighter has `name` and `image` (below `assets`; the character's). From the start of the fight also `health`, `max_health` and `alive`.

The events, each with `t` (when) and `type`. `fighter` is who it happens to: a key of `fighters` or `allies`, or `boss`.

| `type` | Also has |
|--------|----------|
| `attack` | `by` (the attacker), `outcome` (`miss`, `blocked`, `hit` or `crit`), `amount` of damage, `health` after it |
| `damage` | `amount`, `health`: damage by a card's effect |
| `heal` | `amount`, `health` |
| `action` | `name`: the fighter used this action card, which is no weapon. What it does follows as events of its own |
| `saved` | `health`: a card set it |
| `capped` | `health`: their max health dropped below what they had |
| `joined` | Somebody joined late |
| `died` | |

An update brings the events since the last one, and the state after them. So show each event at its `t`, then the state at `time`, as [`boss_fight.js`](src/tg_feature_cards/assets/cues/boss_fight.js) does. To change the look, copy that file to `assets/cards/cues/boss_fight.js` in the project folder and edit the copy.

## Code layout

The game's rules are a pure core; everything around it talks to Twitch, the database and the web (decision [#41](../../docs/decisions.md)). `tests/test_pure_core.py` checks that `domain/` imports nothing of that.

```
src/tg_feature_cards/
  domain/         the rules, no IO, no bus, no asyncio: cards, collections and merging them, catalog checks, characters and
                  loadouts, packs and the pack roll, rules and effects, duel matchmaking, balancing
    combat/       the combat engine: stats and modifiers, the simulation, the timeline
  settings.py     every setting of the feature, and the game the running system works with
  feature.py      connects everything: actions, cues, player page, admin area
  reveal.py       an opened pack → the data of the `cards.pack_opened` cue
  chat.py         chat replies from configured texts
  replies.py      what goes back to Twitch: chat messages, fulfilled and refunded redemptions
  fighters.py     a player as they would fight now, from the database
  store/          the database (see Data): migrations.py: the tables; players.py: players and giving them
                  cards; cards.py: inventories and loadouts; duels.py; boss_fights.py: results and the setup.
                  The rest of the feature uses all of it as `store.<name>`
  player_api.py   player page API
  saving.py       changing the feature's own settings through the manager
  collections/    library.py: collections on disk, and the game's catalog of the enabled ones;
                  upgrade.py: reads files with older names; sharing.py: a collection as one file; rewards.py: triggers seen per pack;
                  api.py, editing.py (saving one card, pack, ...), sharing_api.py, rewards_api.py:
                  the Card catalog page's API
                  (admin.py: what they share)
  duels/          stream.py connects the parts: matchmaking.py: finding an opponent; waiting.py:
                  unanswered challenges and their refunds; fight.py: the fight and its result;
                  queue.py: the replay queue; stats.py: the stats commands; chat.py: what they read
                  from chat; settings.py: settings and texts; replay.py: a fight's timeline → the
                  data of the `cards.duel` cue; history.py: fought duels for the pages
  bosses/         fight.py: a boss fight from sign-up to result; stage.py: what the overlay shows of
                  it, the data of the `cards.boss_fight` live cue; history.py: fought boss
                  fights for the admin area; setup.py: who fights in the next one; status.py: the current one for the admin area;
                  settings.py: settings and texts
  admin/          the rest of the admin area's API, one module per tool: players.py, boss_fight.py,
                  balancing.py, simulators.py (catalog.py: what they choose from)
  simulate.py     the `tgame-duel` dev command
  lab/            the `tgame-combat-lab` dev command: its page, and the duel look in parts
  pages/          player page and admin modules, setup.js: the guided setup; assets/: cue templates and card images
```

## Data

`data/cards.sqlite3` (the folder is `storage.data_dir` in [`app.toml`](../../docs/guide/configuration.md#apptoml)). Tables:

| Table | Columns |
|-------|---------|
| `players` | Twitch user id, login, display name, chosen character (empty: `default_character`; a character they no longer own is kept, but they play the default) |
| `inventory` | player id, card `id`, count |
| `loadouts` | player id, character `id`, slot group `id`, position, card `id` |
| `duels` | time (UTC), the engine's random seed, both player ids and character ids, winner's player id (empty: a draw), duration in combat seconds |
| `boss_fights` | finished boss fights: time (UTC), the engine's random seed, the boss's character id, outcome for the viewers (`won`, `lost`, `time_up`, `draw`), duration in combat seconds, the boss's health at the end and its max health |
| `boss_setup` | who fights in the next boss fight, as set up on the [Boss fight page](#boss-fight-page): one row with JSON |
| `boss_fighters` | who took part: fight id, player id, character id, when they joined (combat seconds, `0`: from the start), health at the end (`0`: died) |

Card and character ids are the prefixed ones (`western/colt`). Copies of cards that no enabled collection has are kept and ignored. A database from before collections is converted once, see [Moving an old card list](#moving-an-old-card-list).

Delete the file to reset all players. Stop the system first.

### Demo data

[`tgame sandbox`](../../docs/guide/cli.md#tgame-sandbox) starts with demo cards and players from `src/tg_feature_cards/demo/`. A real game never uses them:

| File | Content |
|------|---------|
| `files/collections/demo/` | A small neutral collection without images; the tests play with it too |
| `config.toml` | The feature's settings in the sandbox: the collection, starter cards, rewards for two packs |
| `players.toml` | The players with the packs they opened, and how many duels they fought. The same `seed` always gives the same cards and results |

Log in with a player's name (e.g. `Alice`) to see their cards.

## Example configuration

```toml
[settings]
collections = ["western"]
default_character = "western/drifter"
starter_cards = { "western/colt" = 1 }
auto_equip = false

[settings.reveal]
page_ms = 4000

[settings.texts]
player_page = "🃏 {viewer}, your cards: {url}"

[actions.open_pack]
triggers = [
  { kind = "channel_points", title = "Open Starter Pack", cost = 200, args = { pack = "western/starter" } },
]

[actions.show_inventory]
triggers = [{ kind = "chat_command", command = "deck" }]
```

Run `uv run tgame check` after editing.
