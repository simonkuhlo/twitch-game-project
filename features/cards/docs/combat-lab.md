# Combat lab

A page to design what fights look like on the [combat overlay](combat-overlay.md). It shows sample fights with pause, slow motion and scrubbing, and saves the look you made in the game's settings. It isn't part of the running game; both can run at the same time.

```
uv run tgame-combat-lab [--port N] [--no-browser] [--fights FILE] [--config DIR] [--data DIR] [--assets DIR]
```

On Windows you can also double-click [`features\cards\scripts\combat-lab.cmd`](../scripts/combat-lab.cmd). It takes the same options and works like the game's own [shortcuts](../../../docs/guide/cli.md#shortcuts-windows): the window stays open if it ended with an error.

It opens `http://127.0.0.1:8095/` (only this computer can reach it) and uses the enabled collections and the configured rules. What you see is what the overlay shows: the lab gives the same view the same data, only on a clock that you control. Stop the lab with Ctrl+C.

| Part | What it is for |
|------|----------------|
| **Fight** | *Every attack* shows a miss, a block, a hit and a critical hit in turn, as shots and as melee. The others are simulated fights from [`lab/fights.toml`](../src/tg_feature_cards/lab/fights.toml), or your own file with `--fights`. The shipped ones have random characters and cards of your enabled collections: duels, a team duel and a boss fight. Every fight has a fixed seed, so it stays the same between starts until you change the cards or the combat rules. A fight with a card you don't have is left out. How to write one is at the top of the file |
| **View** | The [view](combat-overlay.md#views) that draws it: the one the game uses for this kind of fight, or any other, also one of [your own](combat-overlay.md#your-own-view) |
| **Presentation** | Layout (compact box, full screen, or a small box in a corner), scale, gap between the sides. The background is only for the lab |
| **Components** | How used cards are shown (they flash, the whole loadout is visible, or action cards are visible and passives flash), the action rate (around the portrait, a badge, off), cycling and reloading (ring, bar, off) |
| **Effects** | The look of shots (tracer, smoke trail, flash and impact) and melee attacks (slash, lunge and slash, swung weapon), how a fight starts (fade in, entrance, face-off) and how it ends (banner, the winner steps forward, stamp). Choosing a start or an end plays it |

The look of `sprites` isn't chosen here but in [`[settings.sprites.look]`](settings.md); the lab shows what is saved when it starts.

The last three belong to the [`duel` view](combat-overlay.md#duel) and are grey for others. The framed settings in each tab (fight speed, times for the start and the end, …) apply to duels in every view.

Below the picture: **Playback** is slow motion for everything; at 1x it plays like on the overlay. Drag the slider to any moment, or use the arrow keys. While it is paused, everything stands still, also a shot in the air.

**Saving:**

- **Use in game** saves what differs from the standard in `config/features/cards.toml`: the look and the other settings of [`[settings.duels.replay]`](settings.md), and the chosen view for this kind of fight. The rest of the file and its comments stay. The game uses it after a **restart of the system**. If something else wins over that file (a `.local.toml` file or an environment variable), the lab says so.
- **Standard look** goes back to what the game ships. Press *Use in game* to save that, too.

The lab starts with what is saved. To keep several looks, keep copies of the tables `[settings.duels.replay]` and `[settings.duels.replay.look]`.

**A look from an older version:** the lab used to export a look as `assets/cards/cues/duel.html`. The game doesn't use that file any more; the lab and the [Simulators](admin-area.md#simulators) page tell you if there is one. Its first line lists the choices under `look`, with the same names as in [`[settings.duels.replay.look]`](settings.md): choose them in the lab, press *Use in game* and delete the file. What you changed in it by hand needs a [view of your own](combat-overlay.md#your-own-view).

**Changing the lab:** how to add a choice to the `duel` view is described [there](combat-overlay.md#duel); its button goes into [`lab/page/lab.js`](../src/tg_feature_cards/lab/page/lab.js). [`stage.js`](../src/tg_feature_cards/lab/page/stage.js) plays a fight on the lab's clock: to get to a moment, it starts the view a few seconds earlier and lets it catch up.
