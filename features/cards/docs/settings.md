# Settings

`[settings]` in `config/features/cards.toml`:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `collections` | list of collection ids | `[]` | The enabled [collections](collections.md#collections), folders in `data/cards/collections/`. The first one's name and color count for a rarity several define |
| `default_character` | id of a character card, or omit | the first character of the enabled collections that isn't [restricted](collections.md#restricted-cards) | Every player can play it without owning it; the character of players who haven't chosen one. E.g. `"western/drifter"` |
| `new_collection` | table | Common, Uncommon, Rare, Epic and the types `rifle`, `revolver`, `pistol`, `shotgun`, `arrow`, `melee`; `single`, `double`, `triple` | The `rarities`, `weapon_types` and `fire_modes` a collection created on the Card catalog page starts with |
| `new_reward` | table | `title = "Open {pack}"`, `cost = 300`, `prompt = ""` | The reward the Card catalog page suggests when a pack becomes redeemable. `{pack}` is the pack's name; a title is cut to 45 characters |
| `collection_limits` | table | see below | How big imported collections and uploaded images may be |
| `auto_equip` | boolean | `true` | Put new equipable cards into free matching slots (see [Loadouts and auto-equip](player-page.md#loadouts-and-auto-equip)) |
| `starter_cards` | table: card id → count | `{}` | Cards new players get once, the first time the system sees them (added to the inventory, and auto-equipped like a pack when `auto_equip` is on). Character cards may be listed too: the player can then play that character. Example: `{ "western/colt" = 1 }` (the quotes are needed because of the `/`) |
| `player_page_url` | text (URL) or omit | none (use the player page address from `config/web.toml`) | Link the `show_inventory` command posts in chat. Set it only to override the address built from `config/web.toml` (e.g. a custom/public URL). |
| `combat` | table | see below | Rules for every fight |
| `duels` | table | see below | Challenges, the replay queue and speed, duel texts |
| `boss_fight` | table | see below | Sign-up, limits and texts of [boss fights](duels-and-boss-fights.md#boss-fights) |
| `reveal` | table | see below | How the overlay shows an opened pack |
| `images` | table | see below | Default images for cards, characters and packs without their own |
| `sprites` | table | see below | Pictures and look of the [view `sprites`](combat-overlay.md#sprites) |
| `texts` | table | see below | Chat replies and the names of card kinds |
| `page_title` | text | `"Trading card game"` | Name of this feature's page on the [player page](player-page.md#player-page) |
| `admin_title` | text | `"Cards"` | Names this feature in the [admin area](admin-area.md#admin-area) where several features have tabs for a player |
| `admin_labels` | table | see below | Names of the [player tabs and columns](admin-area.md#admin-area) in the admin area |
| `catalog_title` | text | `"Card catalog"` | Name of the admin area's [catalog editor](admin-area.md#card-catalog-editor) |
| `setup_title` | text | `"Trading card game"` | What the [guided setup](../README.md#before-anyone-can-play) is for. The manager and the admin area show it as *Setup: Trading card game* |
| `balancing_title` | text | `"Balancing"` | Name of the admin area's [balancing page](admin-area.md#balancing) |
| `boss_fight_title` | text | `"Boss fight"` | Name of the admin area's page that controls the [boss fight](admin-area.md#boss-fight-page) |
| `simulators_title` | text | `"Simulators"` | Name of the admin area's [overlay simulators](admin-area.md#simulators) page |
| `balancing` | table | see below | Limits of the [balancing page](admin-area.md#balancing) |
| `simulators` | table | see below | Limits of the [Simulators](admin-area.md#simulators) page |

`[settings.collection_limits]`, for [imports](collections.md#sharing-collections) and uploaded images:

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
| `max_per_side` | `5` | Most fighters on one side of a test duel on the [Simulators](admin-area.md#simulators) page. The more there are, the smaller the overlay shows them |

`[settings.duels]`:

| Key | Default | Meaning |
|-----|---------|---------|
| `challenge_timeout` | `60` | Seconds a challenge waits for `!accept` or a match (at least 5). A reward's points are refunded then |
| `cooldown` | `60` | Seconds a viewer waits between two challenges. Being matched is always possible |
| `max_waiting` | `3` | Replays that may wait while one plays; accepting more is refused |
| `leaderboard_size` | `5` | Players listed by `!leaderboard` (1–20) |
| `page_history` | `10` | Latest duels a viewer sees on their [cards page](player-page.md#player-page) (0–100; 0: only the stats) |
| `admin_history` | `50` | Latest duels of a player the [admin area](admin-area.md#admin-area) lists (1–1000) |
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
| `fade_ms` | `400` | How long the replay takes to disappear. The next show begins after that |
| `step_ms` | `50` | What happens within this time is sent to the overlay together. Keep it below `buffer_ms` of [`[overlays.combat]`](combat-overlay.md) |
| `view` | `"duel"` | The [view](combat-overlay.md#views) that draws duels |
| `look` | see below | What the view `duel` looks like |
| `texts` | see below | Texts in the overlay |

`[settings.duels.replay.look]`, easiest to choose in the [combat lab](combat-lab.md), which shows the result and saves it here:

| Key | Default | Meaning |
|-----|---------|---------|
| `layout` | `"compact"` | `"compact"`: a wide box at the bottom. `"full"`: the whole screen, fighters far apart. `"corner"`: a small box in a corner |
| `corner` | `"bottom-right"` | For the layout `corner`: `"bottom-right"`, `"bottom-left"`, `"top-right"` or `"top-left"` |
| `scale` | `1.0` | Size of everything (0.5–1.5). With `full`, the fighters stay where they are and only change size |
| `gap` | `1.0` | Distance between the sides (0.5–2). It stops where fighters would touch or leave the screen |
| `activation` | `"mixed"` | How used cards are shown. `"cards"`: they flash on their fighter. `"loadout"`: all cards are always visible and light up. `"mixed"`: action cards are always visible, others flash |
| `card_ms` | `800` | How long a flashing card is shown |
| `action_rate` | `"around"` | The time until the next action: `"around"` the portrait, as a `"badge"`, or `"off"` |
| `weapon_progress` | `"ring"` | Cycling and reloading: `"ring"`, `"bar"` or `"off"` |
| `shots` | `"tracer"` | `"tracer"`, `"trail"` (smoke) or `"muzzle"` (flash and impact) |
| `melee` | `"slash"` | `"slash"`, `"lunge"` (and slash) or `"swing"` (the weapon) |
| `intro` | `"entrance"` | How the fight starts, during `intro_ms`: `"fade"`, `"entrance"` or `"versus"` (face-off) |
| `result` | `"spotlight"` | How it ends: `"banner"`, `"spotlight"` (the winner steps forward) or `"stamp"` |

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
| `on_stage`, `preview_on_stage` | `{a}`, `{b}` | Not in chat: what the manager's dashboard calls a replay on the stage, and one from the simulator |
| `won` | `{winner}`, `{loser}`, `{burned}` | The replay ended with a winner |
| `draw` | `{a}`, `{b}`, `{burned}` | The replay ended in a draw |
| `burned` | `{player}`, `{cards}` | Appended as `{burned}` per player who used up consumables |
| `stats` | `{player}`, `{wins}`, `{losses}`, `{draws}` | `!duelstats` |
| `leaderboard` | `{entries}` | `!leaderboard` |
| `leaderboard_entry` | `{rank}`, `{player}`, `{wins}`, `{losses}`, `{draws}` | One entry of it |
| `leaderboard_empty` | | No duels yet |

The defaults are in [`duels/settings.py`](../src/tg_feature_cards/duels/settings.py) (class `DuelTexts`).

`[settings.boss_fight]` (who fights is set up on the [Boss fight page](admin-area.md#boss-fight-page)):

| Key | Default | Meaning |
|-----|---------|---------|
| `sign_up_seconds` | `60` | How long viewers can sign up before the fight starts. It starts later if something else has the [stage](duels-and-boss-fights.md#boss-fights) |
| `time_limit` | `300` | Seconds the fight may take. If the boss is still alive then, it has won. Replaces `time_limit` and `time_limit_winner` of `[settings.combat]`; `min_action_rate` applies as everywhere |
| `max_fighters` | `30` | Most viewers in one fight, those who died included |
| `max_allies` | `3` | Most allies the streamer can add. A saved setup with more has to be changed first |
| `step_ms` | `200` | How often the running fight is brought up to the current time, in milliseconds (20–1000). It doesn't change the fight, only how soon its events are known. Keep it below the `buffer_ms` of the [combat overlay](combat-overlay.md), or the overlay shows them late |
| `admin_history` | `50` | Latest boss fights of a player the [admin area](admin-area.md#admin-area) lists (1–1000) |
| `scenes` | see below | Scenes that open and pause boss fights |
| `overlay` | see below | What the overlay shows |
| `texts` | see below | Chat texts of boss fights |

`[settings.boss_fight.scenes]`, see [Following the scene](duels-and-boss-fights.md#following-the-scene):

| Key | Default | Meaning |
|-----|---------|---------|
| `names` | `[]` | OBS scenes (exact, case-sensitive) that open a boss fight when you enter them and pause it when you leave. Empty: scenes change nothing |
| `next_fight` | `"on_entry"` | When there is a new fight after one has ended: `"on_entry"` (whenever you enter such a scene), `"on_entry_after_break"` (the same, but not within `break_seconds`) or `"repeat"` (also while you stay, every time `break_seconds` are over) |
| `break_seconds` | `300` | Time after the end of a fight, for `next_fight`. `"on_entry"` ignores it |
| `cancel_after_seconds` | not set | Cancel and refund a fight if you stay away this long. Not set: it stays paused until you come back |

`[settings.boss_fight.overlay]`:

| Key | Default | Meaning |
|-----|---------|---------|
| `detailed_fighters` | `10` | How many fighters are shown with picture and health in numbers. The others are compact: name and health bar |
| `view` | `"boss_fight"` | What it looks like: a [view](combat-overlay.md#views) of the combat overlay, the name of a script without `.js` |
| `outro_ms` | `6000` | How long the result is shown, in milliseconds |
| `fade_ms` | `500` | How long it takes to disappear after that, in milliseconds. The next show begins when it is gone |
| `texts` | see below | Texts in the overlay |

`[settings.boss_fight.overlay.texts]`. All get `{boss}`, except `fighters` and `ally`:

| Key | When |
|-----|------|
| `sign_up` | During the sign-up |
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
| `waiting` | `{boss}` | The sign-up time is over, but something else has the stage, e.g. the last duel replays |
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
| `on_stage` | `{boss}` | Not in chat: what the manager's dashboard calls the fight on the stage |

The defaults are in [`bosses/settings.py`](../src/tg_feature_cards/bosses/settings.py) (classes `BossFightTexts` and `BossFightOverlayTexts`).

`[settings.reveal]`:

| Key | Default | Meaning |
|-----|---------|---------|
| `cards_per_page` | `6` | Cards shown at once. Packs with more cards show them in pages, one after another |
| `page_ms` | `6000` | How long each page is shown, in milliseconds. The cue lasts `page_ms` × number of pages |
| `card_variant` | `"compact"` | [Card face](player-page.md#card-face) the cue draws: `"compact"` (image, name, one line) or `"detailed"` (header, image, info bar, details) |

`[settings.images]`, paths relative to the assets folder: `weapon` (`"images/weapon.svg"`), `action` (`"images/action.svg"`), `passive` (`"images/passive.svg"`), `consumable` (`"images/consumable.svg"`), `character` (`"images/character.svg"`, for character cards and the duel replay), `boss` (`"images/boss.svg"`) and `pack` (`"images/pack.svg"`).

`[settings.sprites]`, for characters and weapons without [sprites of their own](collections.md#sprites), paths relative to the assets folder: `hand` (`"images/sprites/hand.svg"`), `weapon` (`"images/sprites/rifle.svg"`) and `weapon_types`, a table weapon type → picture for those that look different (`revolver`, `pistol`, `arrow` and `melee`). Setting `weapon_types` replaces single entries of the table.

`[settings.sprites.look]`, sizes in pixels of a 1920 × 1080 screen:

| Key | Default | Meaning |
|-----|---------|---------|
| `fighter_size` | `110` | How big a fighter is at most (20–400). The more there are, the smaller they get |
| `boss_size` | `300` | How big the boss is (20–600) |
| `ground_height` | `300` | How much of the screen, from the bottom, they walk on (50–1000) |
| `wander` | `1.0` | How far they stroll from their place (0–2). `0`: they stand still |
| `aim_ms` | `350` | How long they take aim (0–2000). `buffer_ms` of [`[overlays.combat]`](combat-overlay.md) limits it: nobody knows of a shot earlier |

`[settings.texts]`. `{placeholders}` are filled in; an unknown placeholder fails at startup.

| Key | Default | Placeholders |
|-----|---------|--------------|
| `player_page` | `"{viewer}, manage your cards here: {url}"` | `{viewer}`, `{url}` (the player page address) |
| `not_set_up` | `"The card game isn't set up yet."` | none (the answer to everything while there are [no cards](../README.md#before-anyone-can-play)) |
| `player_page_unavailable` | `"{viewer}, the player page is not running right now."` | `{viewer}` (used when no player page URL is available) |
| `separator` | `", "` | Between cards |
| `loadout` | `"{viewer} plays {character}: {slots}"` | `{viewer}`, `{character}`, `{slots}` (the joined slot groups) |
| `slot` | `"{slot}: {cards}"` | One slot group: `{slot}` (its name), `{cards}` |
| `slot_separator` | `" \| "` | Between slot groups |
| `empty_slot` | `"-"` | Shown for a slot group without cards |
| `kinds` | `weapon = "Weapon"`, `action = "Action"`, `passive = "Passive"`, `consumable = "Consumable"`, `character = "Character"`, `boss = "Boss"` | Names of the card kinds, in texts and the overlay |
| `conditions` | `health_below = "Below {percent}% health"`, `max_uses = "At most {uses}x per fight"`, `initial_cooldown = "Ready after {seconds}s"` | When an [action card](combat.md#action-cards) can be used, on its card face. Each has the placeholder of its default |
| `restrictions` | `trophy = "Trophy"`, `unobtainable = "Unobtainable"` | Labels on [restricted cards](collections.md#restricted-cards) |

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
