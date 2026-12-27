# Combat

Fights are **simulated instantly** on a virtual clock and produce a **timeline** of events, which the overlay replays (see [Duels](duels-and-boss-fights.md#duels)). The engine is pure code without IO (`domain/combat/`): the same seed always gives the same fight. Rules are in [`settings.combat`](settings.md#settings). The same engine can also run a fight [step by step](#step-by-step), as [boss fights](duels-and-boss-fights.md#boss-fights) do.

## How a fight runs

1. **Initiative**: a random order of all fighters, rolled once per fight. Whenever several things happen at the same moment, it decides who goes first, so no side has a built-in advantage.
2. **Combat start**: every `combat_start` [rule](#rules) fires, in initiative order. Then every fighter starts with their max health.
3. **The character loop**: each fighter waits for their **action rate**, then acts, then waits again. The action is to use the **first ready [action card](#action-cards)** in slot order (slot groups in the character's order, cards in slot order). If none is ready, the fighter does nothing and waits again. The wait after an attack counts modifiers filtered to the weapon just used (that's how [Fanning](#example-cards) speeds up revolvers). Everyone's first action comes after one wait.
4. **Targets**: every attack goes to a random living enemy, see [Targets](#targets).
5. **End**: as soon as only one side has living fighters, it wins (`victory`). Fighters with `support` (the allies of a [boss fight](duels-and-boss-fights.md#boss-fights)) fight like everybody else, but don't keep their side alive: it has lost when all others on it are dead. If the last fighters of all sides die together, it is a draw (`no_survivors`). A fight still running after `time_limit` seconds ends then (`time_limit`), e.g. when nobody can attack: in a **draw**, or with the side `time_limit_winner` as the winner.

At the same moment, cooldowns and modifiers running out come before actions: a card that gets ready at 2.0 s can be used by an action at 2.0 s. A dead fighter doesn't act anymore.

## Step by step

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

## Targets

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

## Action cards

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

## Use weapon

The steps, in order:

1. **Prerequisites**: a weapon without loaded ammo goes straight to step 7 (it reloads). Weapons start loaded, and a weapon is only ready with ammo, so this doesn't happen in practice.
2. **Ammo**: one ammo is used, unless `max_loaded_ammo = 0` (infinite).
3. **Hit roll**: hit chance = character `accuracy` × weapon `accuracy` (both in percent, with modifiers), e.g. 80 % × 75 % = 60 %. A miss goes to step 7.
4. **Base damage**: the weapon's `damage`, with modifiers.
5. **Crit roll**: chance = the character's `crit_chance` (with modifiers, including ones filtered to this weapon). A critical hit multiplies the damage by the weapon's `crit_multiplier`. Then the target's `incoming_hit` or `incoming_crit` rules fire; if one **blocks** the hit, it deals no damage and counts neither as a hit nor as a miss for any rule (go to step 7).
6. **Apply damage** to the target.
7. **End action**: with ammo left (or infinite), the weapon is **cycling** for its `cycle_time`; without, it is **reloading** for its `reload_time`, is then loaded again and cycles once more. After the last of its `max_uses`, it does neither.

Weapon states: `ready` → `cycling` → `ready`, or `ready` → `reloading` → `cycling` → `ready`. A weapon can only be used while `ready`.

## Stats and modifiers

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

## Rules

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

**Consumables** (`kind = "consumable"`) are used up the first time any of their rules fires: they don't fire again in that fight, and the fight's result lists them per fighter (after a [duel](duels-and-boss-fights.md#duels) or a finished [boss fight](duels-and-boss-fights.md#boss-fights), one copy each is then removed from the inventory). Each equipped copy fires on its own.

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

### Reactions

What a `damage_taken` or `lethal_damage` rule causes is a reaction, e.g. hitting back or exploding on death. Reactions can cause further ones, within limits, so that rules never trigger each other forever:

- Damage dealt by a reaction fires no `damage_taken` rules. Two fighters who both hit back do so once per attack.
- `lethal_damage` rules fire once per fighter until everything that followed from the first damage is over. So an explosion can set off the next one, but a fighter saved in the middle of it dies if it hits them again.

The fight ends only after that: whoever takes the last enemy along gets a draw, and wins if their rules also save them.

An `incoming_hit` or `incoming_crit` rule can kill the attacker; the shot already on its way still lands.

A rule with a weapon filter doesn't react to `damage` effects, since no weapon is involved.

## Passives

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

## Example cards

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

## Example passives

| Card | Passive | Rules | Shows |
|------|---------|-------|-------|
| Heirloom Rifle | Zeroed In | `hit`: `damage` + 4, stacking up to 5 times; `miss`: reset the stacks | Only its own weapon, stacks |
| Parade Sabre | Hand Guard | `combat_start`: `max_health` + 20 with `any_weapon` | An effect beyond the weapon |
| Backup Derringer | Covering Fire | `hit` with `any_weapon`: its own `reload_time` × 0.85, stacking up to 4 times | A rule reacting to all weapons |
| Dynamite (action card) | Short Fuse | `damage_taken`: its own `cycle_time` × 0.9 | A passive of a card that isn't a weapon |
| Survivor (character) | Not Today | `lethal_damage`, `max_fires` 1: health set to 1 | A limit per fight |
| Duelist (character) | Adrenaline Rush | `crit`: `action_rate` × 0.6 for 2 seconds; another critical hit starts the 2 seconds anew | A character passive without a limit |

## Timeline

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

## Dev command: `tgame-duel`

Simulates duels with the enabled collections and the configured rules, without starting anything else:

```
uv run tgame-duel <fighter> <fighter> [--seed N] [--runs N] [--config DIR] [--data DIR]
```

A fighter is `<character>:<card>,<card>,...`, with prefixed ids. `--config` and `--data` are the config and data folders (default `config` and `data`). The cards go into the character's slot groups like [auto-equip](player-page.md#loadouts-and-auto-equip) does; cards that don't fit are an error. With `--runs 1` (the default) it prints the timeline; with more, the win rates. Without `--seed` a random seed is used and printed, so a fight can be repeated.

This is the drifter of the [`western` collection above](collections.md#collections) with two Colts against one with a single Colt:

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
