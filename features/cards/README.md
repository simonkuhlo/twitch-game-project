# Cards

The card game. Viewers open **packs** with channel points, collect **cards** and equip them on their **character**. On the [player page](../../docs/guide/player-page.md) they choose their character and equip cards. Combat (duels) comes in later milestones; for now cards are collected, stored and equipped. The design is in [docs/game-plan.md](../../docs/game-plan.md).

| | |
|---|---|
| Feature key | `cards` |
| Package | `tg_feature_cards` |
| Config file | `config/features/cards.toml` (overrides [`defaults.toml`](src/tg_feature_cards/defaults.toml)) |
| Data | `data/cards.sqlite3`: players, their cards and loadouts (see [Data](#data)) |

## Concepts

- **Card**: a collectible with a `kind`. `weapon` cards attack in combat, `trait` cards have an effect that activates on its own, `burn_trait` cards are traits that are used up when they activate. Each card has a **rarity** and a **size** (how much slot capacity it takes).
- **Pack**: decides how many cards a viewer gets, which cards can drop and how often each rarity drops. Every pack gets its own channel point reward.
- **Character**: an archetype with base stats and **slot groups** (e.g. 3 weapon slots). Every player has one active character, the `default_character` until they choose another one on the player page.
- **Inventory**: per player, a count per card.
- **Loadout**: per player and character, which owned cards are equipped in which slot group, in order. Each equipped card uses one owned copy.

## Actions

All are only available while the active scenario includes them. The shipped `config/scenarios.toml` offers `cards.*` in the `lobby` scenario.

### `cards.open_pack`

The viewer opens a pack:

1. The pack is the one named by the trigger's `args.pack` (one trigger per pack, see below).
2. Its cards are rolled (see [Pack rolls](#pack-rolls)).
3. They are added to the viewer's inventory and, with `auto_equip`, put into free matching slots of the viewer's active character.
4. The [`pack_opened`](#cardspack_opened) cue shows them in the overlay.
5. A channel point redemption is marked fulfilled. If something fails before the cards are stored (e.g. the database isn't writable), the handler fails and the game host refunds the redemption; no cue is shown.

Default triggers, one channel point reward per pack:

| Reward | Cost | `args` |
|--------|------|--------|
| **Open Starter Pack** | 300 | `{ pack = "starter" }` |
| **Open Armory Pack** | 1000 | `{ pack = "armory" }` |
| **Open Bag of Tricks** | 800 | `{ pack = "tricks" }` |

Every trigger of this action must have an `args.pack` naming one of the `packs`; otherwise startup fails. To add a pack, add it to `packs` and give it a trigger.

Dev console: `open_pack Alice pack=armory`, or `open_pack Alice` for the first trigger's pack.

### `cards.show_collection`

The bot replies in chat, as a reply to the viewer's message, with the viewer's cards:

```
Alice's cards: Resilience, 3x Hunting Rifle, Pocket Pistol, Rusty Revolver
```

Rarest first, then by name; several copies are shown once with a count. Cards no longer in the catalog are listed last under their `id`. If the list doesn't fit into one chat message (500 characters), the last cards are replaced by "and N more".

Default trigger: chat command **`!cards`**. Dev console: `show_collection Alice` (the reply is printed as `[chat] ...`).

### `cards.show_loadout`

The bot replies with the viewer's active character and what is equipped:

```
Alice plays Gunslinger: Weapons: Hunting Rifle, Rusty Revolver | Traits: Quick Hand | Burn traits: - | Universal: -
```

Default trigger: chat command **`!loadout`**. Dev console: `show_loadout Alice`.

## Pack rolls

A pack first rolls **how many cards** (`amounts`, a weight per count). Then each card is rolled in two steps:

1. **Pick a rarity** by the pack's `rarities` weights.
2. **Pick a card of that rarity** among the cards the pack allows, by the cards' `weight` (default `1`: all equally likely).

Which cards a pack allows is its whitelist: a card is allowed if its `id` is in `cards` **or** its kind is in `kinds`. With both empty, every card is allowed.

Example: the shipped Starter Pack gives 1 card (69 %), 2 cards (29 %) or 3 cards (2 %); each card is Common (70 %), Uncommon (22 %), Rare (6 %) or Epic (2 %).

Startup fails with a clear message if a pack gives a rarity (weight above 0) that none of its allowed cards has, so the configured odds are always the real ones.

## Loadouts and auto-equip

A slot group holds cards up to its `amount`: every equipped card takes up its `size`. A group accepts the card kinds listed in its `kinds` (empty: any kind).

With `auto_equip = true`, each new card goes into the **first** slot group (in the character's order) that accepts its kind and still has room. If none has room, the card only goes to the inventory. A card is equipped at most as often as the player owns it.

Loadouts are stored by card and slot group `id`. If the config changes (a card or group removed, a group made smaller), the parts of a loadout that no longer fit are ignored, not deleted: undoing the change brings them back.

## Player page

The feature adds **Your cards** (title: `page_title`) to the [player page](../../docs/guide/player-page.md), at `/f/cards/`: character choice, the active character's loadout editor and the collection. See the guide for what viewers see.

Saving a loadout replaces the character's whole loadout. The server checks it against the same rules as everywhere: each slot group exists and accepts the kinds put into it, the cards' sizes fit its `amount`, and no card is equipped more often than the player owns it (counted per character: only the active one fights). A loadout that breaks a rule is refused with every reason, and nothing is saved.

API, under `/f/cards/api/` (needs a login; changes need the `X-Tgame` header):

| Route | Body | Answer |
|-------|------|--------|
| `GET /player` | | Everything the page shows: `rarities` (most common first), `cards` the player owns (rarest first, with image URL, kind name and weapon stats), `owned` (card id → copies), `characters` (stats and slot groups), `active_character`, `loadouts` (character id → slot group id → card ids, as the current rules allow) |
| `PUT /character` | `{"character": "<id>"}` | The new player data; `422` for an unknown character |
| `PUT /loadout/<character>` | `{"slots": {"<group>": ["<card id>", ...]}}` | The new player data; `422` with `{"detail": ["<problem>", ...]}`; `404` for an unknown character |

Code: `player_api.py` (routes), `domain/characters.py` (`loadout_problems`), `pages/` (the page: `index.html`, `app.js`, `cards.css`).

## Settings

`[settings]` in `config/features/cards.toml`:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `rarities` | table of rarities | Common, Uncommon, Rare, Epic | One `[settings.rarities.<key>]` table per rarity, **from most common to rarest** (this order sorts the collection reply). Tables merge with the defaults key by key |
| `weapon_types` | list of text | `["rifle", "revolver", "pistol", "shotgun", "arrow", "melee"]` | Allowed `weapon_type` values of weapon cards |
| `action_types` | list of text | `["single", "double", "triple"]` | Allowed `action_type` values of weapon cards |
| `cards` | list of cards, at least 1 | see `defaults.toml` | One `[[settings.cards]]` entry per card. Your list **replaces** the default list as a whole |
| `characters` | list of characters, at least 1 | Gunslinger, Sharpshooter | One `[[settings.characters]]` entry per character. Replaces the default list as a whole |
| `default_character` | character id | `"gunslinger"` | The character of players who haven't chosen one |
| `packs` | list of packs | Starter, Armory, Bag of Tricks | One `[[settings.packs]]` entry per pack. Replaces the default list as a whole |
| `auto_equip` | boolean | `true` | Put new cards into free matching slots (see [above](#loadouts-and-auto-equip)) |
| `reveal` | table | see below | How the overlay shows an opened pack |
| `images` | table | see below | Default images for cards and packs without their own |
| `texts` | table | see below | Chat replies and the names of card kinds |
| `page_title` | text | `"Your cards"` | Name of this feature's page on the [player page](#player-page) |

A rarity, `[settings.rarities.<key>]`:

| Key | Type | Meaning |
|-----|------|---------|
| `name` | text | Shown to viewers, e.g. `"Epic"` |
| `color` | `"#RRGGBB"` | Frame color of the card in the overlay |

How often a rarity drops is set per pack, not here.

A card, `[[settings.cards]]`. All cards:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `id` | text: lowercase letters, digits, `_` | required | Stable key stored in inventories and loadouts. Keep it when renaming the card, or players lose it |
| `name` | text, 1–60 characters | required | Shown to viewers |
| `kind` | `"weapon"`, `"trait"` or `"burn_trait"` | required | Decides the other fields and how combat uses the card |
| `rarity` | rarity key | required | Must be one of the `rarities` |
| `size` | number ≥ 1 | `1` | Slot capacity it takes up when equipped |
| `weight` | number > 0 | `1` | Relative chance among the cards of the same rarity in a pack |
| `description` | text | `""` | Shown on the card in the overlay, e.g. what a trait does |
| `image` | path, or omit | per kind, see `images` | Overlay image, relative to the feature's assets folder. Put new images in `assets/cards/` in the project folder, e.g. `image = "images/colt.png"` → `assets/cards/images/colt.png` |

Weapon cards (`kind = "weapon"`) also have, all required:

| Key | Type | Meaning |
|-----|------|---------|
| `weapon_type` | one of `weapon_types` | Other cards' effects can refer to it |
| `action_type` | one of `action_types` | Other cards' effects can refer to it |
| `damage` | number ≥ 0 | Base damage of a hit |
| `accuracy` | 0–100 | In percent; part of the hit chance |
| `cycle_time` | seconds ≥ 0 | Time after a shot before the weapon is ready again |
| `reload_time` | seconds ≥ 0 | Time to reload when the loaded ammo is used up |
| `max_loaded_ammo` | number ≥ 0 | Shots per reload; `0` never reloads (e.g. melee) |
| `crit_multiplier` | number ≥ 1 | Damage multiplier of a critical hit |

Trait cards (`kind = "trait"` or `"burn_trait"`) have no further fields yet; their effects come with the combat engine (M9).

A character, `[[settings.characters]]`:

| Key | Type | Meaning |
|-----|------|---------|
| `id` | text: lowercase letters, digits, `_` | Stable key stored with players and loadouts |
| `name` | text | Shown to viewers |
| `stats` | table | `max_health` (> 0), `accuracy` (0–100), `crit_chance` (0–100), `action_rate` (seconds between actions, > 0) |
| `slots` | list of slot groups, at least 1 | In order: auto-equip fills the first group with room |

A slot group, an entry of `slots`: `id` (stable key), `name` (shown to viewers), `amount` (capacity, ≥ 1) and `kinds` (list of card kinds it accepts; empty or omitted: any kind).

A pack, `[[settings.packs]]`:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `id` | text: lowercase letters, digits, `_` | required | Named by the `args.pack` of an `open_pack` trigger |
| `name` | text | required | Shown to viewers |
| `amounts` | table: card count → weight | required | E.g. `{ 1 = 69, 2 = 29, 3 = 2 }`. Counts ≥ 1, at least one weight above 0 |
| `rarities` | table: rarity → weight | required | E.g. `{ common = 70, rare = 30 }`. Rarities left out never drop |
| `cards` | list of card ids | `[]` | Whitelist: these cards can drop |
| `kinds` | list of card kinds | `[]` | Whitelist: cards of these kinds can drop. With `cards` empty too, every card can drop |
| `image` | path, or omit | `images.pack` | Overlay image of the pack |

`[settings.reveal]`:

| Key | Default | Meaning |
|-----|---------|---------|
| `cards_per_page` | `6` | Cards shown at once. Packs with more cards show them in pages, one after another |
| `page_ms` | `6000` | How long each page is shown, in milliseconds. The cue lasts `page_ms` × number of pages |

`[settings.images]`, paths relative to the assets folder: `weapon` (`"images/weapon.svg"`), `trait` (`"images/trait.svg"`), `burn_trait` (`"images/burn_trait.svg"`) and `pack` (`"images/pack.svg"`).

`[settings.texts]`. `{placeholders}` are filled in; an unknown placeholder fails at startup.

| Key | Default | Placeholders |
|-----|---------|--------------|
| `collection` | `"{viewer}'s cards: {cards}"` | `{viewer}`, `{cards}` (the joined list) |
| `collection_empty` | `"{viewer} has no cards yet. Open a pack!"` | `{viewer}` |
| `card` | `"{name}"` | `{name}`, `{rarity}`, `{kind}`, `{count}` |
| `stacked_card` | `"{count}x {name}"` | Used instead of `card` for more than one copy; same placeholders |
| `separator` | `", "` | Between cards |
| `more` | `" and {count} more"` | Appended when the list had to be shortened: `{count}` |
| `loadout` | `"{viewer} plays {character}: {slots}"` | `{viewer}`, `{character}`, `{slots}` (the joined slot groups) |
| `slot` | `"{slot}: {cards}"` | One slot group: `{slot}` (its name), `{cards}` |
| `slot_separator` | `" \| "` | Between slot groups |
| `empty_slot` | `"-"` | Shown for a slot group without cards |
| `kinds` | `weapon = "Weapon"`, `trait = "Trait"`, `burn_trait = "Burn trait"` | Names of the card kinds, in texts and the overlay |

## Cues

### `cards.pack_opened`

Shown when a pack is opened: a header ("Alice opened the Starter Pack!") and all cards at once in a grid of up to three per row, each flipping in one after another with a frame and glow in its rarity's color. If the pack has more than `cards_per_page` cards, the grid shows them in pages, each for `page_ms`.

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
| `{{#each pages}}` | One entry per page, with `{{#each cards}}` inside: per card `{{ name }}`, `{{ kind }}` (from `texts.kinds`), `{{ rarity }}` (its name), `{{ color }}`, `{{ image }}` and `{{ description }}` |
| `{{ $assets }}` | Asset folder URL |

To customize it, copy [`assets/cues/pack_opened.html`](src/tg_feature_cards/assets/cues/pack_opened.html) to `assets/cards/cues/pack_opened.html` in the project folder and edit the copy; see [Overlay → Overriding assets](../../docs/guide/overlay.md#overriding-assets). The default images can be replaced the same way, e.g. `assets/cards/images/weapon.svg`.

## Data

`data/cards.sqlite3` (the folder is `storage.data_dir` in [`app.toml`](../../docs/guide/configuration.md#apptoml)). Tables:

| Table | Columns |
|-------|---------|
| `players` | Twitch user id, login, display name, active character (empty: `default_character`) |
| `inventory` | player id, card `id`, count |
| `loadouts` | player id, character `id`, slot group `id`, position, card `id` |

Delete the file to reset all players. Stop the system first.

## Example configuration

```toml
[settings]
auto_equip = false

[settings.reveal]
page_ms = 4000

[settings.texts]
collection = "🃏 {viewer}: {cards}"

# A fourth pack: copy the shipped [[settings.packs]] list here first, since lists
# replace the defaults as a whole, then add:
# [[settings.packs]]
# id = "gold"
# name = "Gold Pack"
# amounts = { 3 = 1 }
# rarities = { rare = 80, epic = 20 }

# Only a cheaper starter pack; the other packs get no reward.
[actions.open_pack]
triggers = [
  { kind = "channel_points", title = "Open Starter Pack", cost = 200, args = { pack = "starter" } },
]

[actions.show_collection]
triggers = [{ kind = "chat_command", command = "deck" }]
```

Run `uv run tgame check` after editing.
