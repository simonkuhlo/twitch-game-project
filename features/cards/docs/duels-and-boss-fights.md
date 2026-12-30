# Duels and boss fights

How viewers fight each other, and a boss together. What happens within a fight is in [Combat](combat.md#combat).

## Duels

1. **Challenge.** `!duel @bob` challenges Bob; `!duel` alone or the reward *Wait for a duel* challenges anyone. Both need something to attack with: a weapon, or another action card that damages enemies. A challenge waits `challenge_timeout` seconds; it then expires without a message. Between two challenges, a viewer waits `cooldown` seconds.
   - **Match.** If a fitting challenge waits already, the duel starts without `!accept`, whatever the `cooldown`. For a viewer who wants anyone, that is the oldest challenge addressed to them, or else the oldest open one. For a viewer who names somebody, it is that player's challenge, if it is open or addressed to the viewer. Someone who waits but can't attack any more is passed over.
2. **Answer.** Bob types `!accept` or `!decline`; an open challenge is accepted by whoever types `!accept` first and can attack. Pending challenges live in memory: a restart forgets them.
3. **Fight.** On accept, both players' **active characters** (see [Concepts](../README.md#concepts)) with their current loadouts fight (the challenger is side 0). The fight is [simulated](combat.md#combat) right away; its result is stored and used-up consumables are removed from the inventory (and from loadouts holding more copies than are left), in one transaction.
4. **Replay.** The [`cards.duel`](actions.md#cardsduel) cue replays the fight in the overlay. Replays play **one after another**, and take turns with everything else on the [stage](../../../docs/guide/overlay.md#stages) of the [combat overlay](combat-overlay.md), also of other features: at most `max_waiting` wait while one plays; accepting more is refused ("the arena is full"). Chat gets `starting` when a replay begins and the result (`won` or `draw`) when it ends, so chat doesn't spoil the fight. If you cancel a replay on the [dashboard](../../../docs/guide/manager.md#stages-and-overlays), the result is posted right away. `!duelstats` already counts a duel whose replay is still waiting.
5. **Glory only.** Duels change no cards except used-up consumables; they count wins, losses and draws.

**During a [boss fight](#boss-fights)**, from the opening of its sign-up to its end, there are no duels: the actions `duel`, `accept_duel` and `decline_duel` are off, and so is the reward. Challenges that wait when the sign-up opens are cancelled, and paid ones refunded. Duels fought before are still shown, before the boss fight starts. The admin area plays no test duels meanwhile.

**Replay speed** is set in `[settings.duels.replay]`: `speed = 1` replays in real combat time (the default), `speed = 2` twice as fast. With `max_seconds` set, longer fights are sped up so the fight part takes at most that long.

**What the replay looks like** is up to the cue's template, which you design in the [combat lab](cues.md#combat-lab): layout, how used cards are shown, how fighters and action cards show their progress, and the look of attacks. The settings only say what the replay tells: its speed and times, what counts as fast, and what is too fast to follow. The [Simulators](admin-area.md#simulators) page plays a test duel with settings you haven't saved yet.

## Boss fights

Viewers fight a boss together, in real time. The boss is a card of the kind `boss` with cards in its slots. An admin chooses both on the [Boss fight page](admin-area.md#boss-fight-page), from all enabled collections, and can put allies on the viewers' side. The boss fights by the same rules as everybody else, and doesn't get stronger with more fighters.

1. **Sign-up.** [`open_boss_fight`](actions.md#cardsopen_boss_fight) opens it for `sign_up_seconds`. Viewers join with the reward *Join boss fight*. There are [no duels](#duels) from now until the end. If something else has the [stage](../../../docs/guide/overlay.md#stages) when the time is up, e.g. the last duel replays, the fight waits for that, and viewers can still sign up. If nobody can fight at the end, there is no fight.
2. **Start.** Everybody who signed up fights with their active character and the loadout they have **at this moment**, so they can still change it during the sign-up. Everybody needs an action card, but it doesn't have to attack: healing the others counts too. Who has none equipped any more is left out and refunded, but may join again.
3. **Joining late.** Until the end, others can join with the same reward. They enter at once, with full health and the loadout they have then ([details](combat.md#step-by-step)). There is room for `max_fighters` in total: those who died count too.
4. **The fight** runs on the [combat engine](combat.md#combat), kept in step with the real clock. A loadout changed during the fight counts only for the next one.
5. **The end.** The viewers win if the boss dies. The boss wins if all viewers are dead, or if it is still alive after `time_limit` seconds. If the boss and the last fighter die together, it is a draw. The fight is [stored](development.md#data), and the consumables that fired are used up, both or neither. The result is posted in chat and shown in the overlay for `overlay.outro_ms`. Only then are duels and the next boss fight possible.

The [combat overlay](combat-overlay.md) shows all of it, from the sign-up to the result. **Add it to OBS** as a source of its own; the general overlay doesn't show boss fights. The fight has the overlay's [stage](../../../docs/guide/overlay.md#stages) from the sign-up until the result is gone, also while it is paused, so other shows on that stage wait. If something else is on the stage when the sign-up opens, viewers see the sign-up only once that is over. They can join meanwhile: chat announces it, and the reward is there.

**Allies** are fighters of the streamer, each with a name, a character or boss, and any cards, e.g. to help when few viewers are there. They fight from the start of the fight and count as nobody: they take none of the `max_fighters` places, a fight doesn't start with them alone, and it is lost when all viewers are dead, however many allies are left. Texts that count or name fighters mean the viewers. Allies are not stored with the fight. There can be up to `max_allies`; none is fine.

The [admin area](admin-area.md#boss-fight-page) opens the sign-up, starts the fight before the time is up, pauses it and cancels it. During a **pause**, the time of the sign-up or the fight stands still, but viewers can still join. Cancelling its show on the [dashboard](../../../docs/guide/manager.md#stages-and-overlays) cancels the fight, too; once the result is shown, it only ends that. A **cancelled** fight has no result: everybody is refunded, no consumables are used up, and nothing is stored.

There is one boss fight at a time. It lives in memory: if the system stops, the fight is lost and everybody is refunded. A fight that doesn't reach its end is not stored and uses up no consumables. The [admin area](admin-area.md#admin-area) shows the finished ones of each player.

### Following the scene

A boss fight can open, pause and continue with your OBS scene. List the scenes in [`[settings.boss_fight.scenes]`](settings.md):

```toml
[settings.boss_fight.scenes]
names = ["Boss fight"]
```

Then:

- **Entering** one of them opens the sign-up, as long as a fight is [set up](admin-area.md#boss-fight-page). If you left a fight there, it continues instead.
- **Leaving** them pauses the sign-up or the fight, whoever opened it. Switching from one of these scenes to another changes nothing.
- **After a fight**, `next_fight` decides when the next one opens: whenever you enter such a scene (`"on_entry"`, the default), the same but not within `break_seconds` after the last fight (`"on_entry_after_break"`), or again and again while you stay (`"repeat"`, with `break_seconds` in between). With `"on_entry_after_break"`, a visit that begins too early has no fight at all. A cancelled fight counts for no break, but ends the repetition until you enter the scene again.
- **If you don't come back**, the fight stays paused, and there are no duels. Cancel it on the Boss fight page, or let `cancel_after_seconds` do it: everybody is refunded, and the next visit opens a new one.

What you do on the [Boss fight page](admin-area.md#boss-fight-page) wins. A fight you paused there isn't continued or cancelled by a scene, and one you continued there goes on in the other scene.

The scene names must match OBS exactly. Each of these scenes also needs a [scenario](../../../docs/guide/configuration.md#scenariostoml) that offers `cards.join_boss_fight`, or nobody can join. If your other scenes show the combat overlay too, they show the paused fight.

Without OBS, try it with `scene Boss fight` in the [dev console](../../../docs/guide/cli.md#tgame-dev). The break is forgotten on a restart, and a fight opens right away if you start the game in such a scene.

### Moving an old boss

The settings `boss` and `loadout` of `[settings.boss_fight]` are gone; the config is refused while they are there. To move a boss:

1. Remove both from `config/features/cards.toml`.
2. In the boss's `collection.toml`, change its `kind` from `"character"` to `"boss"`. Keep its id: the fights already stored refer to it. Players who own a copy keep it, but can't play it any more. If it was the only card of its rarity in a character pack, add another one. If players should never get it or its cards, make them [unobtainable](collections.md#restricted-cards).
3. Start the system, choose the boss and its cards on the [Boss fight page](admin-area.md#boss-fight-page) and save.
