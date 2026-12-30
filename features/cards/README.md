# Cards

The card game. Viewers open **packs** with channel points, collect **cards** (characters included) and equip them on their **character**. On the [player page](../../docs/guide/player-page.md) they choose one of their characters and equip cards. Viewers **duel** each other from chat: the [combat engine](docs/combat.md#combat) simulates the fight and the overlay replays it ([Duels](docs/duels-and-boss-fights.md#duels)). Together they fight a boss in real time ([Boss fights](docs/duels-and-boss-fights.md#boss-fights)); the [`tgame-duel`](docs/combat.md#dev-command-tgame-duel) dev command simulates fights without the rest of the system. Why it works the way it does is in the [decisions](../../docs/decisions.md) (#41–#76 and later rows about cards).

| | |
|---|---|
| Feature key | `cards` |
| Package | `tg_feature_cards` |
| Config file | `config/features/cards.toml` (overrides [`defaults.toml`](src/tg_feature_cards/defaults.toml)) |
| Cards and packs | `data/cards/collections/<id>/`, one folder per [collection](docs/collections.md#collections). **None ship with the game** |
| Data | `data/cards.sqlite3`: players, their cards and loadouts (see [Data](docs/development.md#data)) |

| Page | What's in it |
|------|--------------|
| [Collections](docs/collections.md) | Making, sharing and changing cards and packs; every field of a card and a pack; how a pack is rolled |
| [Actions](docs/actions.md) | What viewers can do with commands and channel points |
| [Player page](docs/player-page.md) | The page where players equip their cards, its API, auto-equip, how a card is drawn |
| [Duels and boss fights](docs/duels-and-boss-fights.md) | From the challenge or sign-up to the result |
| [Combat](docs/combat.md) | The rules of a fight: targets, action cards, stats, rules, passives, the timeline; the `tgame-duel` dev command |
| [Admin area](docs/admin-area.md) | Editing players, the boss fight, balancing, simulators, the card catalog editor, and their API |
| [Settings](docs/settings.md) | Every setting, and an example configuration |
| [Cues](docs/cues.md) | What the general overlay shows and the data its templates get |
| [Combat overlay](docs/combat-overlay.md) | The overlay for fights: views, how to make your own, and the data they get |
| [Combat lab](docs/combat-lab.md) | The page to try out and choose what fights look like |
| [Code and data](docs/development.md) | Code layout, database, demo data |

## Before anyone can play

The game ships without cards. Until an enabled [collection](docs/collections.md#collections) has at least one character, every command answers `texts.not_set_up`, redemptions are refunded, the player page says the same, and the log and `tgame check` warn about it. To set it up, click **Setup: Trading card game** in the [manager](../../docs/guide/manager.md#guided-setup). The setup opens in the admin area (`/admin/setup/cards`) and has three steps; no file has to be edited:

| Step | What it does | Done when |
|------|--------------|-----------|
| **Get cards** | Says that no cards are included, and offers to [import a collection](docs/collections.md#sharing-collections) or make one. Lists your collections and what they still lack. **Restart now** makes the game use them | The running game has a character and a pack |
| **Make a pack redeemable** | Title and cost of the channel point reward that opens a pack, saved to `config/features/cards.toml`. Can be skipped without Twitch | A running pack has a reward |
| **Open a test pack** | Plays a pack opening on the overlay. Nobody receives the cards | You opened one |

The manager shows the feature as ready when the first step is done. The setup can be opened again at any time.

The same without the setup:

1. Start the system and open the player page's admin area → **Card catalog** ([who is an admin](../../docs/guide/player-page.md#admin-area)).
2. **New collection**: give it a name and an id. It is created with the rarities and types of `new_collection` and enabled.
3. On its tab **Cards**, create at least one character, then weapons, other action cards and passives; on **Packs**, the packs.
4. Restart the system in the manager.
5. Give each pack a channel point reward: open the pack, tick *Redeemable* under **Reward**, *Save reward*, and restart again. More: [`cards.open_pack`](docs/actions.md#cardsopen_pack).

If someone gave you an exported collection, use **Import a collection** instead of steps 2 and 3, see [Sharing collections](docs/collections.md#sharing-collections).

## Concepts

- **Collection**: a self-contained set of cards and packs with their images, rarities, types and credits, see [Collections](docs/collections.md#collections). The **catalog** is what all enabled collections contain together.
- **Card**: a collectible with a `kind` and a **rarity**. **Action cards** are what a character acts with: `weapon` cards attack, `action` cards do anything else, e.g. heal. `passive` cards have an effect that activates on its own, `consumable` cards do too, but are used up when they activate. `character` cards are characters, `boss` cards are characters only [boss fights](docs/duels-and-boss-fights.md#boss-fights) have. All but characters and bosses are **equipable**: they go into slot groups and have a **size** (how much slot capacity they take). Cards can be [restricted](docs/collections.md#restricted-cards): trophies can't be used, unobtainable cards never reach a player. Action cards, characters and bosses can have a [passive](docs/combat.md#passives): an effect that comes with the card.
- **Pack**: decides how many cards a viewer gets, which cards can drop and how often each rarity drops. It draws only cards of its own collection. Every pack gets its own channel point reward.
- **Character**: a card with base stats and **slot groups** (e.g. 3 weapon slots). A player can play the characters they own a copy of, and always the `default_character`. Every player has one active character, the `default_character` until they choose another one on the player page. If they lose the card of their chosen character, they play the default one again; the choice is kept, so getting the card back brings it back.
- **Inventory**: the cards a player owns, a count per card. (A *collection* is always a set of cards, whoever owns them.)
- **Loadout**: per player and character, which owned cards are equipped in which slot group, in order. Each equipped card uses one owned copy.
- **Duel**: one viewer challenges another in chat, or two who wait for a duel are matched; their active characters fight, and the overlay replays it.
- **Fight**: two (or more) sides of characters with their loadouts, simulated instantly into a **timeline** of events (see [Combat](docs/combat.md#combat)).
