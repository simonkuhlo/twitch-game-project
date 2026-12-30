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

## `cards.duel`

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

The template is one file, [`assets/cues/duel.html`](../src/tg_feature_cards/assets/cues/duel.html), with style and markup. Make your own with the [combat lab](#combat-lab), or write one by hand and put it at `assets/cards/cues/duel.html`. Character images go to `assets/cards/images/`.

## Combat lab

A page to design what the duel replay looks like. It replays fights with pause, slow motion and scrubbing, and writes the finished look to a file the game uses. It isn't part of the running game; both can run at the same time.

```
uv run tgame-combat-lab [--port N] [--no-browser] [--fights FILE] [--config DIR] [--data DIR] [--assets DIR]
```

On Windows you can also double-click [`features\cards\scripts\combat-lab.cmd`](../scripts/combat-lab.cmd). It takes the same options and works like the game's own [shortcuts](../../../docs/guide/cli.md#shortcuts-windows): the window stays open if it ended with an error.

It opens `http://127.0.0.1:8095/` (only this computer can reach it) and uses the enabled collections and the configured rules. What you see is what the overlay shows: the lab uses the same replay data, template and template engine. **Playback** is slow motion for everything; at 1x it plays like on the overlay. Stop it with Ctrl+C.

| Part | What it is for |
|------|----------------|
| **Fight** | *Every attack* shows a miss, a block, a hit and a critical hit in turn, as shots and as melee. The others are simulated fights from [`lab/fights.toml`](../src/tg_feature_cards/lab/fights.toml), or your own file with `--fights`. The shipped ones (*Random …*) have random characters and cards of your enabled collections; fights with cards of your own go into a file of yours. Every fight has a fixed seed, so it stays the same between starts until you change the cards or the combat rules. A fight with a card you don't have is left out. How to write one is at the top of the file |
| **Presentation** | Layout (compact box, full screen, or a small box in a corner), scale, gap between the sides. The background is only for the lab |
| **Components** | How used cards are shown (they flash, the whole loadout is visible, or action cards are visible and passives flash), the action rate (around the portrait, a badge, off), cycling and reloading (ring, bar, off). |
| **Effects** | The look of shots (tracer, smoke trail, flash and impact) and melee attacks (slash, lunge and slash, swung weapon), how a fight starts (fade in, entrance, face-off) and how it ends (banner, the winner steps forward, stamp). Choosing a start or an end plays it |

The framed *settings of the game* in each tab (fight speed, times for the start and the end, …) are there to try out. They start with your saved settings and aren't part of the look: save them on the [Simulators](admin-area.md#simulators) page.

**Exporting a look:**

- **Use in game** writes it to `assets/cards/cues/duel.html` in the project folder, where it [replaces](../../../docs/guide/overlay.md#overriding-assets) the game's standard look. The next duel uses it, without a restart. Delete the file to get the standard look back. A file that isn't from the lab is only replaced after asking.
- **Download** saves the same file somewhere else, e.g. to keep several looks. **Open a file** continues with an exported one: the choices are stored in its first line. The lab starts with the look the game uses.
- **Standard look** goes back to what the game ships.

The first line also has the version of the replay's data (`DATA_VERSION` in [`duels/replay.py`](../src/tg_feature_cards/duels/replay.py)). If the game changes that data later, the Simulators page says that the look needs a new export: open it in the lab and press *Use in game* again. Changes made to an exported file by hand are lost then.

**Changing the lab:** a look is put together from the files in [`lab/look/`](../src/tg_feature_cards/lab/look/): the markup `duel.html`, `base.css` for all looks, and one file per choice (`<option>-<choice>.css`). For a new choice, add the file, the value in [`look.py`](../src/tg_feature_cards/lab/look.py) and the button in [`page/lab.js`](../src/tg_feature_cards/lab/page/lab.js). The game's own `assets/cues/duel.html` is the standard look; `uv run tgame-combat-lab --standard` writes it again after a change (a test checks it).
