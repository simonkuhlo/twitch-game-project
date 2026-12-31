# Code and data

For developers: where things are in the code, and what the feature stores.

## Code layout

The game's rules are a pure core; everything around it talks to Twitch, the database and the web (decision [#41](../../../docs/decisions.md)). `tests/test_pure_core.py` checks that `domain/` imports nothing of that.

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
                  queue.py: replays taking turns on the stage; stats.py: the stats commands; chat.py: what they read
                  from chat; settings.py: settings and texts; history.py: fought duels for the pages
  bosses/         stream.py connects the parts: scenes.py: opens, pauses and continues it with the
                  scene; fight.py: a boss fight from sign-up to result; show.py: what the
                  combat overlay shows of it; history.py: fought boss
                  fights for the admin area; setup.py: who fights in the next one; status.py: the current one for the admin area;
                  settings.py: settings and texts
  combat_overlay/ the `cards.combat` overlay, for every kind of fight: description.py: the state and
                  events of a fight; show.py: a fight on the overlay while it has the stage; replay.py: a
                  finished fight, sent as if it were happening; look.py: what the `duel` view
                  looks like; sprites.py: the pictures and look for the `sprites` view. Its scripts and styles are in assets/overlays/
  admin/          the rest of the admin area's API, one module per tool: players.py, boss_fight.py,
                  balancing.py, simulators.py (catalog.py: what they choose from)
  simulate.py     the `tgame-duel` dev command
  lab/            the `tgame-combat-lab` dev command: its page, sample fights, and saving.py,
                  which writes the settings file
  pages/          player page and admin modules, setup.js: the guided setup; assets/: cue templates and card images
```

## Data

`data/cards.sqlite3` (the folder is `storage.data_dir` in [`app.toml`](../../../docs/guide/configuration.md#apptoml)). Tables:

| Table | Columns |
|-------|---------|
| `players` | Twitch user id, login, display name, chosen character (empty: `default_character`; a character they no longer own is kept, but they play the default) |
| `inventory` | player id, card `id`, count |
| `loadouts` | player id, character `id`, slot group `id`, position, card `id` |
| `duels` | time (UTC), the engine's random seed, both player ids and character ids, winner's player id (empty: a draw), duration in combat seconds |
| `boss_fights` | finished boss fights: time (UTC), the engine's random seed, the boss's character id, outcome for the viewers (`won`, `lost`, `time_up`, `draw`), duration in combat seconds, the boss's health at the end and its max health |
| `boss_setup` | who fights in the next boss fight, as set up on the [Boss fight page](admin-area.md#boss-fight-page): one row with JSON |
| `boss_fighters` | who took part: fight id, player id, character id, when they joined (combat seconds, `0`: from the start), health at the end (`0`: died) |

Card and character ids are the prefixed ones (`western/colt`). Copies of cards that no enabled collection has are kept and ignored. A database from before collections is converted once, see [Moving an old card list](collections.md#moving-an-old-card-list).

Delete the file to reset all players. Stop the system first.

### Demo data

[`tgame sandbox`](../../../docs/guide/cli.md#tgame-sandbox) starts with demo cards and players from `src/tg_feature_cards/demo/`. A real game never uses them:

| File | Content |
|------|---------|
| `files/collections/demo/` | A small neutral collection without images; the tests play with it too |
| `config.toml` | The feature's settings in the sandbox: the collection, starter cards, rewards for two packs |
| `players.toml` | The players with the packs they opened, and how many duels they fought. The same `seed` always gives the same cards and results |

Log in with a player's name (e.g. `Alice`) to see their cards.
