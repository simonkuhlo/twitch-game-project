# Actions

All are only available while the active scenario includes them. The shipped `config/scenarios.toml` offers `cards.*` in the `lobby` scenario.

## `cards.open_pack`

The viewer opens a pack:

1. The pack is the one named by the trigger's `args.pack` (one trigger per pack, see below).
2. Its cards are rolled (see [Pack rolls](collections.md#pack-rolls)).
3. They are added to the viewer's inventory and, with `auto_equip`, equipable cards are put into free matching slots of the viewer's active character. A pulled character card only makes the character playable; the viewer switches to it on the player page.
4. The [`pack_opened`](cues.md#cardspack_opened) cue shows them in the overlay.
5. A channel point redemption is marked fulfilled. If something fails before the cards are stored (e.g. the database isn't writable), the handler fails and the game host refunds the redemption; no cue is shown.

There are no default triggers, since no packs ship. The simple way to give a pack a channel point reward is the pack's page in the [Card catalog](admin-area.md#card-catalog-editor). Everything else, like a chat command that opens a pack, goes into the manager's settings or `config/features/cards.toml`, where that page saves its rewards too:

```toml
[[actions.open_pack.triggers]]
kind = "channel_points"
title = "Open Starter Pack"
cost = 300
args = { pack = "western/starter" }
```

Every trigger of this action must have an `args.pack`. A pack that an enabled collection doesn't have is refused when the config is loaded; a pack of a collection that isn't enabled is a warning, and redeeming it is refunded. A pack that no trigger opens is fine (you may only hand it out in the admin area), but the log and `tgame check` name such packs: `No reward or command opens these packs: western/armory`.

Dev console: `open_pack Alice pack=western/starter`, or `open_pack Alice` for the first trigger's pack.

## `cards.show_inventory`

The bot replies in chat, as a reply to the viewer's message, with a link to the player page where the viewer manages their character and inventory:

```
Alice, manage your cards here: http://localhost:8092/f/cards/
```

The URL comes from the running player page (`config/web.toml`), or from `settings.player_page_url` when set as an override. The text comes from `settings.texts.player_page` (`{viewer}`, `{url}`); when no URL is available, `settings.texts.player_page_unavailable` is used.

Default trigger: chat command **`!inventory`**. Dev console: `show_inventory Alice` (the reply is printed as `[chat] ...`).

## `cards.show_loadout`

The bot replies with the viewer's active character and what is equipped:

```
Alice plays Gunslinger: Weapons: Hunting Rifle, Rusty Revolver | Passives: Quick Hand | Consumables: - | Universal: -
```

Default trigger: chat command **`!loadout`**. Dev console: `show_loadout Alice`.

## `cards.duel`

`!duel @name` challenges a viewer; `!duel` alone, or the channel point reward, is an **open challenge**: the viewer waits for anyone. If somebody who fits waits already, the two are matched and fight at once, see [Duels](duels-and-boss-fights.md#duels). Refused (with a chat reply) if the viewer names themselves or someone who has never played, has nothing equipped to attack with, is still in their `cooldown` and nobody fits, or if somebody fits but the arena is full (`max_waiting`). A new challenge replaces the viewer's pending one.

Redemptions are **fulfilled when the viewer gets a duel**, by a match or because someone accepts. In every other case the points are refunded: refused, declined, replaced by a new challenge, nobody came within `challenge_timeout`, a [boss fight](duels-and-boss-fights.md#boss-fights) opens, or the system (or its Twitch service) is stopped. Only after a crash do you have to [refund by hand](../../../docs/guide/twitch.md#redemptions-are-handled-exactly-once).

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

## `cards.accept_duel`

Accepts the oldest challenge addressed to the viewer, or else the oldest open challenge (not their own). The fight is simulated and stored at once, consumables are used up, and the replay is queued for the overlay. Refused if there's no challenge for the viewer, if one of the two has nothing equipped to attack with, or if the arena is full (`max_waiting` replays already wait). A refusal never uses up the challenge: it stays open, for others too, until it times out. If several viewers accept the same challenge at once, one gets the duel and the others get the next challenge open to them, if there is one.

Default trigger: chat command **`!accept`**. Dev console: `accept_duel Bob`.

## `cards.decline_duel`

Declines the oldest challenge addressed to the viewer. Open challenges can't be declined; they expire.

Default trigger: chat command **`!decline`**.

## `cards.duel_stats`

Replies with the viewer's wins, losses and draws, or another viewer's with `!duelstats @name`:

```
Alice: 3 wins, 1 losses, 0 draws.
```

Default trigger: chat command **`!duelstats`**.

## `cards.duel_leaderboard`

Replies with the `leaderboard_size` players with the most wins (then fewest losses):

```
🏆 Top duelists: 1. Alice (3W/1L), 2. Bob (1W/3L)
```

Default trigger: chat command **`!leaderboard`**.

## `cards.open_boss_fight`

Opens the sign-up for a [boss fight](duels-and-boss-fights.md#boss-fights). Available while a [setup](admin-area.md#boss-fight-page) that works is saved and no boss fight is going on. A redemption is fulfilled at once.

Usually you open it on the admin area's [Boss fight](admin-area.md#boss-fight-page) page instead. No default triggers: whoever can use a command or reward for this action can start a boss fight. Dev console: `open_boss_fight`.

## `cards.join_boss_fight`

The viewer joins the [boss fight](duels-and-boss-fights.md#boss-fights): during the sign-up, or later while the fight runs. Refused with a chat message if they take part already (each viewer joins once per fight, also after dying), have no action card equipped, or the fight is full.

The action, and with it the reward, is available **only from the sign-up to the end of the fight**, and not while it is full. Redemptions are **fulfilled when the fight has ended**. The points are refunded if the viewer is refused or no longer has an action card when the fight starts, if the fight is cancelled or fails, or if the system (or its Twitch service) is stopped. If only the Twitch service is restarted, the fight goes on, and who was refunded still takes part. Only after a crash do you have to [refund by hand](../../../docs/guide/twitch.md#redemptions-are-handled-exactly-once).

Default trigger: the channel point reward **Join boss fight** (100 points). Change it like [the reward for duels](#cardsduel). Dev console: `join_boss_fight Alice`.
