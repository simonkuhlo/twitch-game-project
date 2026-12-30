# Admin area

In the player page's [admin area](../../../docs/guide/player-page.md#admin-area), the feature adds five tabs to every player (their names and the columns below are `admin_labels`; if other features have tabs too, `admin_title` is put in front):

- **Overview**: active character, cards owned, duel results.
- **Inventory**: the cards with their copies, editable (character cards included: setting a count gives or takes a character), filters, *Give card*, *Open pack for them*, *Take all cards*.
- **Characters**: the characters the player can play and those whose loadout is still kept, with *Make active* (only for characters they own; a stored choice they no longer own is pointed out) and every loadout, drawn as slots like on the cards page: used and total per slot group, each card as wide as its size.
- **Duels**: the latest `duels.admin_history` duels, to delete.
- **Boss fights**: the latest `boss_fight.admin_history` boss fights they took part in, with the result, when they joined and whether they survived, to delete.

The player list finds every player in `players` by login or display name and gets three columns: cards owned (every copy), duels won and lost. What admins see and can do is described in the guide.

API, under `/f/cards/api/admin/` (admins only; changes need the `X-Tgame` header). Ids in paths are the prefixed ones (`.../cards/western/colt`). Every route answers `404` for a player the feature doesn't know; changes answer with the new player data and are logged with the admin's login.

| Route | Body | Answer / effect |
|-------|------|-----------------|
| `GET /players/<id>` | | `player`, `cards` (the whole catalog rarest first with `owned`, `kind` and `image` URL, then cards owned but no longer in the catalog with `known: false` and both `null`; `size` is the slots a card takes, `null` for characters; `restriction`: the label of a [restricted card](collections.md#restricted-cards) or `null`; `obtainable`: whether the player can be given copies), `characters` (every character: `playable`, slot groups and cleaned `loadout`), `active_character` (the one they play), `chosen_character` (the stored choice, `null` if none; differs while they don't own it), `packs`, `stats` (`wins`, `losses`, `draws`), `duels` (latest first: `id`, `fought_at`, `character`, `opponent`, `opponent_character`, `result` `win`/`loss`/`draw`, `duration`), `duels_shown`, `boss_fights` (latest first: `id`, `fought_at`, `boss`, `outcome` `won`/`lost`/`time_up`/`draw` for the viewers, `duration`, `boss_health` at the end, `boss_max_health`, `fighters` (how many), and the player's `character`, `joined_at` (combat seconds) and `health` at the end), `boss_fights_shown` |
| `PUT /players/<id>/cards/<card>` | `{"count": n}` (0–10000) | Owns exactly `n` copies; copies no longer owned are unequipped (the last ones first). A card no longer in the catalog can only be set to 0, and an unobtainable one only be taken away (`422`) |
| `POST /players/<id>/packs/<pack>` | | Rolls the pack and gives the cards like a redemption would (with `auto_equip`), but without cue or chat. Answers `{"cards": [names], "data": ...}` |
| `PUT /players/<id>/character` | `{"character": "<id>"}` | `422` for an unknown character, a trophy, or one the player doesn't own |
| `PUT /players/<id>/loadout/<character>` | `{"slots": {...}}` | Checked like the player page's; `422` with the problems |
| `DELETE /players/<id>/cards` | | Removes every card and loadout and forgets the chosen character; duels and boss fights stay |
| `DELETE /players/<id>/duels/<duel>` | | Forgets one of the player's duels (both players' stats change; burned cards stay used up); `404` if it isn't theirs |
| `DELETE /players/<id>/duels` | | Forgets all of the player's duels |
| `DELETE /players/<id>/boss_fights/<fight>` | | Forgets that the player took part in this boss fight; the others keep theirs, and a fight nobody is left in is deleted (burned cards stay used up); `404` if they didn't take part |
| `DELETE /players/<id>/boss_fights` | | The same for all of the player's boss fights |
| `GET /boss_fight` | | The boss fight now: `boss` (name, `null` if there is no setup that works), `phase` (`none`, `sign_up`, `waiting` while something else has the stage, `fight` or `over`), `paused`, `auto_paused` (paused by [leaving the scene](duels-and-boss-fights.md#following-the-scene)), `seconds_left` (`null` if unknown), `boss_health`, `boss_max_health`, `fighters` (`id`, `name`, `character`, `health`, `max_health`; both `null` before the fight), `allies` (the same), `places` |
| `GET /boss_fight/setup` | | Who fights in the next boss fight: `setup` (`null` if none was saved; else `boss`: `character` and `loadout`, `allies`: a list with `name`, `character`, `loadout`), `problems` (why there can't be a fight with it), `max_allies` |
| `PUT /boss_fight/setup` | the `setup` | Saves it; answers like `GET`. `422` with the problems if a card is unknown or doesn't fit. A fight that is open or running stays as it is |
| `POST /boss_fight/<command>` | | `open`, `start`, `pause`, `resume` or `cancel`. Answers like `GET`; `409` with the reason if it isn't possible now |
| `GET /catalog` | | For the balancing/simulator pages: `characters` (characters, then bosses, with their `kind`, slot groups and the `kinds` each accepts), `rarities`, `cards` (the equipable ones, rarest first, with everything the player page shows about a card), `all_cards` (every card), `packs`, `default_runs`, `max_duels`, `max_per_side` |
| `POST /balance` | `{"contenders": [{"name", "character", "loadout": {group: [ids]}}, ...], "runs": n, "seed": s}` (2–20 contenders; `seed` optional) | `names`, `runs`, `seed`, `matchups[i][j]` (row against column: `wins`, `losses`, `draws`, `win_rate`, `average_duration`; `null` on the diagonal), `overall` per contender. `422` with the reason if a loadout breaks a rule (nobody has to own the cards) or it would be more than `balancing.max_duels` duels |
| `POST /simulate/pack` | `{"pack": id, "viewer": name, "cards": [ids]}` (`viewer` default `"Preview"`; `cards` empty/omitted: roll from the pack) | Plays the `pack_opened` overlay cue and returns `{"pack", "viewer", "cards"}` (names). No inventory change, no redemption. `404` unknown pack, `422` unknown card ids |
| `POST /simulate/duel` | `{"sides": [[fighters], [fighters]], "seed": n, "replay": {...}}` (`seed` and `replay` optional; a fighter is `{"name", "character", "loadout": {group: [ids]}}` like in `/balance`, names must differ; `replay` like `[settings.duels.replay]`, only for this replay) | Simulates one fight and enqueues the `duel` overlay replay (silent: no chat, no duel record, no burn). Returns `{"seed", "winners", "duration"}` (`winners`: names, empty for a draw). `409` when the replay arena is full, `422` for a bad loadout, side or replay setting |
| `GET /simulate/fighters?count=n` | | `n` random fighters: `character` and a `loadout` for it |
| `GET /simulate/replay` | | `replay` (the saved `[settings.duels.replay]`; what runs, if no manager answers), `json_schema`, to build the form from, and `data_version`, which an exported [look](cues.md#combat-lab) has to match |
| `PUT /simulate/replay` | the replay settings | Saves them through the manager; real duels use them after a restart. `409` if they can't be saved (e.g. set in a `.local.toml` file), `503` while no manager runs |

The [Card catalog page](#card-catalog-editor) works on the collection files, so its routes exist even while nothing is enabled:

| Route | Body | Answer / effect |
|-------|------|-----------------|
| `GET /collections` | | `collections` (every folder with a `collection.toml`: `id`, `name`, `author`, `license`, `version`, `enabled`, `cards` and `packs` (counts), `restart_needed`, `error` if the file is invalid) and `set_up` (whether the running system has cards to play with) |
| `POST /collections` | `{"id": "<id>", "name": "..."}` | Creates a collection from `new_collection` and adds it to `collections` through the manager. `409` if it exists or the settings can't be saved, `503` while no manager runs |
| `GET /collections/<id>` | | `collection` (as in the file), `versions` (of its parts, for saving them: `cards` and `packs` by id, `rarities`, `details`), `error`, `enabled`, `usage` (what disabling it affects: `owned` copies, `used_by`, `needed` if nobody could play without it), `kind_names`, `owned` (card id without prefix → copies all players own), `assets` (URL that images are relative to), `restriction_names` (the labels of [restricted cards](collections.md#restricted-cards)), `condition_texts` (`texts.conditions`), `default_images` (kind → URL for cards without one), `images` (paths of those there), `image_types`, `rule_options` (the `triggers`, `stats`, `targets` and `preferences` rules can name; `own_attacks` and `blockable`: triggers with special rules; `of_any_action`: the stats that count for action cards that are no weapon), `folder`, `restart_needed` (the file, or whether it is enabled, differs from what runs) |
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

## Boss fight page

The admin area's **Boss fight** page (title `boss_fight_title`) shows the current [boss fight](duels-and-boss-fights.md#boss-fights), controls it, and sets up the next one. It has the phase, the time left, the boss's health, and everybody who takes part, viewers and allies, with their character and health, refreshed every second.

| Button | When | What it does |
|--------|------|--------------|
| *Open sign-up* | No boss fight, and there is a boss | Saves the setup if you changed it, then opens like the action [`open_boss_fight`](actions.md#cardsopen_boss_fight) |
| *Start now* | Sign-up, once somebody has joined | Ends the sign-up. If something else has the stage, e.g. a duel replay, the fight waits for that. Goes on if it was paused |
| *Pause*, *Continue* | Until the end | Stops the time, and lets it go on. The overlay shows `overlay.texts.paused` |
| *Cancel fight* | Until the end | Asks first, then ends it without a result: points back, no consumables used up |

If a fight [follows the scene](duels-and-boss-fights.md#following-the-scene) and you left it, the page says so; *Continue* lets it go on anyway.

The buttons take effect within `step_ms`. After the end or a cancellation, the page says *Over* until the overlay has shown it (`overlay.outro_ms`); then the next one can be opened.

**Who fights** is below. Choose the boss among the `boss` cards of the enabled collections, and fill its slots as described in [Editing a fighter](#editing-a-fighter). *Add an ally* puts a random fighter on the viewers' side, to be named and changed like the boss. All cards can be used, also [unobtainable ones](collections.md#restricted-cards).

*Save* keeps the setup in the [database](development.md#data), for every fight until you change it, also for one opened by the action. It needs no restart. While a fight is going on, you can set up the next one. If a card of the saved setup is gone (its collection was disabled, or the card doesn't fit any more), the page says so and has left it out: check the setup and save it again. Until then, no boss fight can be opened.

## Balancing

The admin area's **Balancing** page (title `balancing_title`) answers "is this card too strong?": build two or more loadouts (a character and the cards in its [slots](#editing-a-fighter)), or add a player's current loadout by searching for them. *Simulate* runs `n` duels for every pair with the current catalog and `combat` rules, and shows a win-rate matrix (row against column, green at 60 % and above, red at 40 % and below; hover for wins, losses, draws and the average length) plus each loadout's overall win rate.

Sides alternate between duels, so the engine's side order can't skew the result, and duel `k` uses the seed `seed + k`: the same loadouts and seed always give the same numbers. Leave the seed empty for a random one (shown with the result). The loadouts are kept in the browser. The same simulation is behind [`tgame-duel`](combat.md#dev-command-tgame-duel).

### Editing a fighter

The loadouts here and the fighters of the [duel simulator](#simulators) are edited the same way. Every slot group shows how many slots are used and how many there are (*2 / 3*); a card is as wide as the slots it takes, and free slots are marked *empty*. Selecting a group opens the cards for it below the fighter, one group at a time on the page; *Done* or selecting it again closes them. From there it works like the player page's *Loadout* tab: *Equip*, a click or drag and drop, *Replace…* when the group is full, and *‹*, *×* and *›* to reorder and remove. Cards that don't fit are listed with the reason.

Nobody has to own the cards, so a card can be used any number of times. Cards can't be dragged to another fighter. Choosing another character keeps the cards: each stays in its group if it can, else it goes into the first one with room, and cards that fit nowhere are dropped. Loadouts kept in the browser go through the same when the page opens, so cards and slots that no longer exist disappear.

## Simulators

The admin area's **Simulators** page (title `simulators_title`) previews overlay cues without touching player data. Each simulator is a tab with an address of its own (`.../simulators/pack`, `.../simulators/duel`); what was entered stays when switching:

- **Pack opening**: pick a pack and either roll it with its real odds or choose exact cards to show, set the viewer name, then play the `pack_opened` cue on the overlay. Nothing is saved and no cards are given to anyone.
- **Duel replay**: set up the left and the right side, then simulate one real fight and play its `duel` replay on the overlay (with a `seed`, always the same fight). No duel is recorded, no consumables are consumed, and no chat message is sent. The preview takes its turn on the [stage](../../../docs/guide/overlay.md#stages) like real duels, so it doesn't overlap anything; if the arena is full, the page shows an error.
  - **Fighters**: each side has 1 to `simulators.max_per_side` fighters, each with a name, a character and its cards in slots (see [Editing a fighter](#editing-a-fighter)). *Add fighter* adds an empty one, *Add random fighter* one with random cards, *Add a player* a player's current loadout, in the same slots; *Remove* takes one away. The sides are kept in the browser.
  - **Randomize** gives one fighter, a side or everyone another character with random cards that fit: at least one, up to as many as there is room for, starting with one to attack with. Names stay.
  - **Replay settings** opens a form with everything in `[settings.duels.replay]` (what it looks like is designed in the [combat lab](cues.md#combat-lab)). *Play on overlay* uses the form's values for this replay only. *Save for real duels* writes them to the config file through the manager (`tgame run` or `tgame dev`); real duels use them after a **system restart**.

## Card catalog editor

The admin area's **Card catalog** page (title `catalog_title`) creates and edits [collections](collections.md#collections). It lists them with their number of cards and packs and their state; below are **New collection** and **Import a collection**. Each collection, card and pack has a page of its own, so reload, Back and bookmarks work. A collection has four tabs:

- **Cards** (weapons, other action cards, passives and consumables, characters, bosses): a list to search, filter by kind and rarity, and sort. *New* creates a card, a name opens one, with *Duplicate* and *Delete*. Next to the form, the card is shown as players see it, updated as you type. *Players can* [restricts](collections.md#restricted-cards) the card. Action cards have their cycle time and the conditions for [when they are ready](combat.md#action-cards) (an empty field: no condition), weapons also a damage-per-second estimate, characters and bosses their threat and whom they [prefer to attack](combat.md#targets), and a table of their slot groups (name, number, accepted kinds; the order is the order auto-equip fills them). A card's image is chosen from the collection's or uploaded.
- **Packs**: the list shows what opens each pack. A pack's page has the numbers of cards and the rarities with their weights and the resulting chances, which cards it contains, and its **reward**.
- **Rarities & types**: rarities with name, color, order and what [players can](collections.md#restricted-cards) do with their cards, and the weapon types and fire modes, each with the number of cards using it.
- **Details**: name and credits, and what concerns the whole collection: **Enable** / **Disable**, **Export** and **Remove collection** (see [Sharing collections](collections.md#sharing-collections)). Disabling and removing first say what is affected: copies players own, rewards, default character, starter cards.

**The rule builder** edits what a card does by itself: *When* (trigger) *with* (weapons) → (effect). A rule can have several effects, a card several rules. For an action card that is no weapon, *When it is used* has the same effects without a trigger. It writes the [rules](combat.md#rules) and offers only what works together, e.g. blocking only before a hit lands, and healing and damage only once the fight runs. Under *More* are a limit per fight, named stacks, and for an action card's passive whether it concerns the fighter's (other) weapons too. Changing the trigger drops what no longer fits it.

**Saving**: every page has its own *Save* and asks before unsaved changes are lost. The server checks the whole collection each time and says what is wrong; nothing is written then. If somebody else changed the same card meanwhile, you are told instead of overwriting it; different cards don't get in each other's way. If several parts of a `collection.toml` edited by hand are broken, fix them in the file: the page can only save a part once the rest is valid. Comments in the file are lost. Uploaded images are stored in the folder at once; one no card uses does no harm and isn't exported. You can also put images into the folder yourself. Changes are used **after a system restart** (the page says so while the file differs from what runs).

**Ids** of cards, packs, rarities and slot groups are made from the name (a card's or pack's can be typed instead) and are fixed once saved, since players' copies, loadouts and rewards refer to them. Deleting a card that players own keeps their copies in the database, but they are ignored (see [Data](development.md#data)); the page warns first.

**A pack's reward** is a channel point reward with a title, cost, description, cooldown and color, suggested by `new_reward`. It belongs to your channel, not to the collection, so it has **its own *Save reward***: it writes the `open_pack` triggers to `config/features/cards.toml` through the manager. Two rewards can't have the same title. Chat commands and further rewards that open the pack are named, but edited in the manager. A pack that still has a reward can't be deleted: switch *Redeemable* off and save the reward first (no restart needed in between).
