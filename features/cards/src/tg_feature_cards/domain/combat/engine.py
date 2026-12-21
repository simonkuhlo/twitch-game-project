"""The combat engine: a discrete-event simulation of a fight on a virtual clock.

Nothing waits in real time. Things that will happen later (a character's next action, a
weapon finishing its reload, a modifier running out) go into a priority queue ordered by
their time; the engine pops the earliest one, jumps the clock to it, runs it, and repeats,
until one side is dead or the time limit is reached. The only randomness comes from the
``random.Random`` passed in, so the same seed always gives the same fight.

How a fight runs:

1. Initiative: a random order of all fighters, rolled once. It breaks ties whenever things
   happen at the same time, so no side has a built-in advantage.
2. ``combat_start`` traits fire, in initiative order. Then every fighter's health is set to
   their max health.
3. Every fighter loops: wait for the action rate, then act. The action is *Use weapon* with
   the first ready weapon in slot order; without one, the fighter does nothing and waits
   again. The wait after an attack counts modifiers filtered to the weapon just used.
4. The fight ends when only one side has living fighters (``victory``), or after
   ``time_limit`` seconds (``time_limit``, a draw).

At the same moment, weapon timers and expiring modifiers come before actions, so a weapon
that gets ready at 2.0 s can be used by an action at 2.0 s.
"""

import heapq
import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from pydantic import Field

from tg_feature_cards.domain.base import StrictModel
from tg_feature_cards.domain.cards import Card, Character, TraitCard, WeaponCard
from tg_feature_cards.domain.characters import clean_loadout
from tg_feature_cards.domain.combat.stats import Modifier, base_value, evaluate
from tg_feature_cards.domain.combat.timeline import (
    Attack,
    CardBurned,
    CombatEnded,
    CombatResult,
    CombatStarted,
    Died,
    FighterInfo,
    HealthSet,
    ModifierAdded,
    ModifierEnded,
    Reloaded,
    Reloading,
    TimelineEvent,
    TraitFired,
)
from tg_feature_cards.domain.traits import (
    BlockEffect,
    Effect,
    ModifyEffect,
    ResetEffect,
    SetHealthEffect,
    Stat,
    Target,
    Trigger,
    WeaponFilter,
)


class CombatRules(StrictModel):
    """Rules for every fight."""

    time_limit: float = Field(default=60, gt=0)
    """Seconds of combat time. A fight still running then ends in a draw."""
    min_action_rate: float = Field(default=0.1, gt=0)
    """Shortest possible wait between two actions, whatever traits do to the action rate."""


@dataclass(frozen=True, kw_only=True)
class Combatant:
    """A fighter as it enters a fight: name, character and equipped cards in slot order."""

    name: str
    character: Character
    weapons: tuple[WeaponCard, ...] = ()
    traits: tuple[TraitCard, ...] = ()


def combatant(
    name: str,
    character: Character,
    loadout: Mapping[str, Sequence[str]],
    cards: Mapping[str, Card],
) -> Combatant:
    """The fighter a stored loadout gives: its cards in slot group order, then slot order."""
    weapons: list[WeaponCard] = []
    traits: list[TraitCard] = []
    for card_ids in clean_loadout(character, loadout, cards).values():
        for card_id in card_ids:
            match cards[card_id]:
                case WeaponCard() as weapon:
                    weapons.append(weapon)
                case TraitCard() as trait:
                    traits.append(trait)
                case Character():  # never in a cleaned loadout: characters aren't equipable
                    pass
    return Combatant(name=name, character=character, weapons=tuple(weapons), traits=tuple(traits))


def simulate(
    sides: Sequence[Sequence[Combatant]], rules: CombatRules, rng: random.Random
) -> CombatResult:
    """Run a fight between ``sides`` (each a list of fighters) and return its result."""
    if len(sides) < 2 or not all(sides):
        raise ValueError("a fight needs at least two sides with at least one fighter each")
    names = [fighter.name for side in sides for fighter in side]
    if len(set(names)) != len(names):
        raise ValueError(f"fighter names must be unique: {names}")
    return _Combat(sides, rules, rng).run()


# --- Runtime state (exists only during one fight) -------------------------------------

type WeaponState = Literal["ready", "cycling", "reloading"]


@dataclass(eq=False, kw_only=True)
class _Weapon:
    card: WeaponCard
    slot: int
    ammo: int | None
    """Loaded ammo; ``None``: infinite (``max_loaded_ammo = 0``). Weapons start loaded."""
    state: WeaponState = "ready"


@dataclass(eq=False, kw_only=True)
class _Trait:
    card: TraitCard
    burned: bool = False


@dataclass(eq=False, kw_only=True)
class _Fighter:
    name: str
    side: int
    character: Character
    weapons: list[_Weapon]
    traits: list[_Trait]
    rank: int = 0
    """Position in the initiative order."""
    health: float = 0
    alive: bool = True
    blocking: bool = False
    """A ``block`` effect stops the hit being resolved right now."""
    modifiers: list[Modifier] = field(default_factory=list[Modifier])
    burned: list[str] = field(default_factory=list[str])


_TIMERS = 0  # phase of weapon timers and expiring modifiers: before actions at the same time
_ACTIONS = 1


class _Combat:
    def __init__(
        self, sides: Sequence[Sequence[Combatant]], rules: CombatRules, rng: random.Random
    ) -> None:
        self.rules = rules
        self.rng = rng
        self.now = 0.0
        self.events: list[TimelineEvent] = []
        self.queue: list[tuple[float, int, int, int, Callable[[], None]]] = []
        self.sequence = 0
        self.winner: int | None = None
        self.ended = False
        self.fighters = [
            _Fighter(
                name=c.name,
                side=side_index,
                character=c.character,
                weapons=[
                    _Weapon(card=card, slot=slot, ammo=card.max_loaded_ammo or None)
                    for slot, card in enumerate(c.weapons)
                ],
                traits=[_Trait(card=card) for card in c.traits],
            )
            for side_index, side in enumerate(sides)
            for c in side
        ]

    # --- Main loop ---

    def run(self) -> CombatResult:
        initiative = list(self.fighters)
        self.rng.shuffle(initiative)
        for rank, fighter in enumerate(initiative):
            fighter.rank = rank
        for fighter in initiative:
            fighter.health = self.stat(fighter, "max_health")  # for set_health's cap
            self.fire(fighter, "combat_start")
        for fighter in self.fighters:
            fighter.health = self.stat(fighter, "max_health")
            self.schedule(self.stat(fighter, "action_rate"), _ACTIONS, fighter, self.act(fighter))
        self.events.insert(
            0,
            CombatStarted(
                t=0,
                fighters=tuple(self.info(fighter) for fighter in self.fighters),
                initiative=tuple(fighter.name for fighter in initiative),
            ),
        )

        while self.queue and not self.ended:
            time, _, _, _, run = heapq.heappop(self.queue)
            if time > self.rules.time_limit:
                break
            self.now = time
            run()
        if not self.ended:
            self.now = self.rules.time_limit
            self.emit(CombatEnded(t=self.now, winner=None, reason="time_limit"))
        return CombatResult(
            winner=self.winner,
            duration=self.now,
            health={fighter.name: fighter.health for fighter in self.fighters},
            burned={fighter.name: tuple(fighter.burned) for fighter in self.fighters},
            timeline=tuple(self.events),
        )

    def schedule(
        self, delay: float, phase: int, fighter: _Fighter, run: Callable[[], None]
    ) -> None:
        # Rounded so that 0.4 + 0.6 and 1.0 count as the same moment.
        time = round(self.now + delay, 6)
        self.sequence += 1
        heapq.heappush(self.queue, (time, phase, fighter.rank, self.sequence, run))

    def emit(self, event: TimelineEvent) -> None:
        self.events.append(event)

    def stat(self, fighter: _Fighter, stat: Stat, weapon: _Weapon | None = None) -> float:
        card = weapon.card if weapon else None
        base = base_value(stat, fighter.character.stats, card)
        value = evaluate(stat, base, fighter.modifiers, card)
        if stat == "action_rate":
            return max(value, self.rules.min_action_rate)
        return value

    def info(self, fighter: _Fighter) -> FighterInfo:
        return FighterInfo(
            name=fighter.name,
            side=fighter.side,
            character=fighter.character.id,
            max_health=self.stat(fighter, "max_health"),
            weapons=tuple(weapon.card.id for weapon in fighter.weapons),
            traits=tuple(trait.card.id for trait in fighter.traits),
        )

    # --- The character loop ---

    def act(self, fighter: _Fighter) -> Callable[[], None]:
        def run() -> None:
            if not fighter.alive:
                return
            weapon = next((w for w in fighter.weapons if w.state == "ready"), None)
            if weapon is not None:
                self.use_weapon(fighter, weapon)
            # else: "do nothing", just wait again
            if fighter.alive and not self.ended:
                wait = self.stat(fighter, "action_rate", weapon)
                self.schedule(wait, _ACTIONS, fighter, self.act(fighter))

        return run

    def use_weapon(self, fighter: _Fighter, weapon: _Weapon) -> None:
        """The steps of *Use weapon* from the design doc."""
        target = next(
            (f for f in self.fighters if f.alive and f.side != fighter.side), None
        )  # simplest targeting: the first living enemy
        if target is None:
            return
        card = weapon.card
        self.fire(fighter, "before_attack", card)
        # 1. Check prerequisites: no ammo → straight to the end (reload).
        if weapon.ammo is not None and weapon.ammo <= 0:
            self.end_action(fighter, weapon)
            return
        # 2. Use one ammo, unless infinite.
        if weapon.ammo is not None:
            weapon.ammo -= 1
        # 3. Hit roll: character accuracy * weapon accuracy.
        hit_chance = (
            self.stat(fighter, "accuracy", weapon) * self.stat(fighter, "weapon_accuracy", weapon)
        ) / 100
        hit = self.rng.random() * 100 < hit_chance
        damage = 0.0
        crit = False
        if hit:
            # 4. Base damage, 5. crit roll and multiplier.
            damage = self.stat(fighter, "damage", weapon)
            crit = self.rng.random() * 100 < self.stat(fighter, "crit_chance", weapon)
            if crit:
                damage *= self.stat(fighter, "crit_multiplier", weapon)
            # The target's traits may block the hit.
            target.blocking = False
            self.fire(target, "incoming_crit" if crit else "incoming_hit", card)
        blocked = hit and target.blocking
        if blocked:
            damage = 0.0
        self.emit(
            Attack(
                t=self.now,
                fighter=fighter.name,
                target=target.name,
                weapon=card.id,
                slot=weapon.slot,
                hit_chance=hit_chance,
                hit=hit,
                crit=crit,
                blocked=blocked,
                damage=damage,
                target_health=max(target.health - damage, 0),
                ammo=weapon.ammo,
            )
        )
        if blocked:
            pass  # neither a hit nor a miss for anybody's traits
        elif hit:
            # 6. Apply damage.
            self.damage(target, damage, weapon=card)
            if self.ended:
                return
            self.fire(fighter, "hit", card)
            if crit:
                self.fire(fighter, "crit", card)
        else:
            self.fire(fighter, "miss", card)
        # 7. End action: cycle, or reload when out of ammo.
        self.end_action(fighter, weapon)
        self.fire(fighter, "after_attack", card)

    def damage(self, target: _Fighter, amount: float, *, weapon: WeaponCard) -> None:
        target.health -= amount
        if target.health > 0:
            self.fire(target, "damage_taken", weapon)
            return
        target.health = 0
        self.fire(target, "lethal_damage", weapon)
        if target.health <= 0:
            self.die(target)

    def die(self, fighter: _Fighter) -> None:
        fighter.alive = False
        self.emit(Died(t=self.now, fighter=fighter.name))
        standing = {f.side for f in self.fighters if f.alive}
        if len(standing) <= 1:
            self.ended = True
            self.winner = next(iter(standing), None)
            self.emit(CombatEnded(t=self.now, winner=self.winner, reason="victory"))

    # --- Weapon states: ready → cycling → ready, or ready → reloading → cycling → ready ---

    def end_action(self, fighter: _Fighter, weapon: _Weapon) -> None:
        if weapon.ammo is None or weapon.ammo > 0:
            self.start_cycling(fighter, weapon)
            return
        weapon.state = "reloading"
        reload_time = self.stat(fighter, "reload_time", weapon)
        self.emit(
            Reloading(
                t=self.now,
                fighter=fighter.name,
                weapon=weapon.card.id,
                slot=weapon.slot,
                until=round(self.now + reload_time, 6),
            )
        )

        def reloaded() -> None:
            weapon.ammo = weapon.card.max_loaded_ammo
            self.emit(
                Reloaded(t=self.now, fighter=fighter.name, weapon=weapon.card.id, slot=weapon.slot)
            )
            self.start_cycling(fighter, weapon)

        self.schedule(reload_time, _TIMERS, fighter, reloaded)

    def start_cycling(self, fighter: _Fighter, weapon: _Weapon) -> None:
        weapon.state = "cycling"

        def ready() -> None:
            weapon.state = "ready"

        self.schedule(self.stat(fighter, "cycle_time", weapon), _TIMERS, fighter, ready)

    # --- Traits ---

    def fire(self, owner: _Fighter, trigger: Trigger, weapon: WeaponCard | None = None) -> None:
        """Run the owner's rules for ``trigger``, in slot order."""
        weapon_type = weapon.weapon_type if weapon else None
        action_type = weapon.action_type if weapon else None
        for trait in owner.traits:
            if trait.burned:
                continue
            if trigger == "lethal_damage" and owner.health > 0:
                break  # already saved by an earlier trait: don't use up more
            if trigger in ("incoming_hit", "incoming_crit") and owner.blocking:
                break  # already blocked by an earlier trait
            for rule in trait.card.rules:
                if rule.on != trigger or not rule.matches(weapon_type, action_type):
                    continue
                if rule.health_below is not None and (
                    owner.health >= self.stat(owner, "max_health") * rule.health_below / 100
                ):
                    continue
                self.emit(
                    TraitFired(t=self.now, fighter=owner.name, card=trait.card.id, trigger=trigger)
                )
                for effect in rule.effects:
                    self.apply(owner, trait.card, effect)
                if trait.card.kind == "burn_trait":
                    trait.burned = True
                    owner.burned.append(trait.card.id)
                    self.emit(CardBurned(t=self.now, fighter=owner.name, card=trait.card.id))
                    break

    def targets(self, owner: _Fighter, target: Target) -> list[_Fighter]:
        match target:
            case "self":
                return [owner]
            case "enemies":
                return [f for f in self.fighters if f.alive and f.side != owner.side]
            case "all":
                return [f for f in self.fighters if f.alive]

    def apply(self, owner: _Fighter, card: TraitCard, effect: Effect) -> None:
        match effect:
            case ModifyEffect():
                for target in self.targets(owner, effect.target):
                    self.add_modifier(owner, target, card, effect)
            case ResetEffect():
                for target in self.targets(owner, effect.target):
                    removed = [m for m in target.modifiers if m.stack == effect.stack]
                    if removed:
                        target.modifiers = [m for m in target.modifiers if m not in removed]
                        self.emit(
                            ModifierEnded(
                                t=self.now,
                                fighter=target.name,
                                card=removed[0].card,
                                stat=removed[0].stat,
                                reason="reset",
                                count=len(removed),
                            )
                        )
            case BlockEffect():
                owner.blocking = True
            case SetHealthEffect():
                owner.health = min(effect.health, self.stat(owner, "max_health"))
                self.emit(
                    HealthSet(t=self.now, fighter=owner.name, card=card.id, health=owner.health)
                )

    def add_modifier(
        self, owner: _Fighter, target: _Fighter, card: TraitCard, effect: ModifyEffect
    ) -> None:
        stacks = 1
        if effect.stack is not None:
            same = [m for m in target.modifiers if m.stack == effect.stack]
            if len(same) >= effect.max_stacks:
                target.modifiers.remove(same[0])  # the oldest one makes room
                same = same[1:]
            stacks = len(same) + 1
        until = round(self.now + effect.duration, 6) if effect.duration else None
        modifier = Modifier(
            stat=effect.stat,
            add=effect.add,
            multiply=effect.multiply,
            only=WeaponFilter(weapon_types=effect.weapon_types, action_types=effect.action_types),
            card=card.id,
            stack=effect.stack,
            until=until,
        )
        target.modifiers.append(modifier)
        self.emit(
            ModifierAdded(
                t=self.now,
                fighter=target.name,
                source=owner.name,
                card=card.id,
                stat=effect.stat,
                add=effect.add,
                multiply=effect.multiply,
                weapon_types=effect.weapon_types,
                action_types=effect.action_types,
                until=until,
                stacks=stacks,
            )
        )
        if effect.duration:

            def expire() -> None:
                if modifier in target.modifiers:
                    target.modifiers.remove(modifier)
                    self.emit(
                        ModifierEnded(
                            t=self.now,
                            fighter=target.name,
                            card=card.id,
                            stat=effect.stat,
                            reason="expired",
                        )
                    )

            self.schedule(effect.duration, _TIMERS, target, expire)
