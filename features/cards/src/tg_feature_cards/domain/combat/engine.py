"""The combat engine: a discrete-event simulation of a fight on a virtual clock.

Nothing waits in real time. Things that will happen later (a character's next action, a
weapon finishing its reload, a modifier running out) go into a priority queue ordered by
their time; the engine pops the earliest one, jumps the clock to it, runs it, and repeats,
until one side is dead or the time limit is reached. The only randomness comes from the
``random.Random`` passed in, so the same seed always gives the same fight.

:func:`simulate` runs a whole fight at once. :class:`Combat` runs it step by step, so that a
caller with a real clock can keep it in step with that clock, pause it (by not advancing it)
and change it from outside (:meth:`Combat.join`). What came from outside is recorded with its
combat time: the same seed, fighters and inputs always give the same fight.

How a fight runs:

1. Initiative: a random order of all fighters, rolled once. It breaks ties whenever things
   happen at the same time, so no side has a built-in advantage.
2. ``combat_start`` rules fire, in initiative order. Then every fighter's health is set to
   their max health.
3. Every fighter loops: wait for the action rate, then act. The action is *Use weapon* with
   the first ready weapon in slot order; without one, the fighter does nothing and waits
   again. The wait after an attack counts modifiers filtered to the weapon just used. Every
   attack picks its target anew, see :mod:`.targeting`.
4. The fight ends when only one side is still standing (``victory``), when nobody is left
   (``no_survivors``: a draw), or after ``time_limit`` seconds (``time_limit``: a draw, unless
   the rules name a winner). A side stands as long as one of its fighters lives who isn't just
   there for support (:attr:`Combatant.support`).

At the same moment, weapon timers and expiring modifiers come before actions, so a weapon
that gets ready at 2.0 s can be used by an action at 2.0 s.

Rules come from the character's passive, the weapons' passives (in slot order) and the
traits (in slot order), and fire in that order: a passive that saves its owner fires before a
burn trait is used up.
"""

import heapq
import random
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from pydantic import Field

from tg_feature_cards.domain.base import StrictModel
from tg_feature_cards.domain.cards import Card, Character, TraitCard, WeaponCard, rules_of
from tg_feature_cards.domain.characters import clean_loadout
from tg_feature_cards.domain.combat.stats import Modifier, base_value, evaluate
from tg_feature_cards.domain.combat.targeting import Candidate, target_weights
from tg_feature_cards.domain.combat.timeline import (
    Attack,
    CardBurned,
    CombatEnded,
    CombatResult,
    CombatStarted,
    Cycling,
    DamageDealt,
    Died,
    EndReason,
    FighterInfo,
    FighterJoined,
    Healed,
    HealthSet,
    Idled,
    ModifierAdded,
    ModifierEnded,
    Reloaded,
    Reloading,
    TargetingEnded,
    TargetingSet,
    TimelineEvent,
    TraitFired,
    Waiting,
)
from tg_feature_cards.domain.traits import (
    OWN_ATTACK_TRIGGERS,
    REACTION_TRIGGERS,
    BlockEffect,
    DamageEffect,
    Effect,
    HealEffect,
    ModifyEffect,
    ResetEffect,
    SetHealthEffect,
    SetTargetingEffect,
    Stat,
    Target,
    Targeting,
    TraitRule,
    Trigger,
    WeaponFilter,
)


class CombatRules(StrictModel):
    """Rules for every fight."""

    time_limit: float = Field(default=60, gt=0)
    """Seconds of combat time. A fight still running then ends."""
    time_limit_winner: int | None = Field(default=None, ge=0, le=1)
    """Who wins at the time limit: the first side (0) or the second (1). ``None``: a draw."""
    min_action_rate: float = Field(default=0.1, gt=0)
    """Shortest possible wait between two actions, whatever traits do to the action rate."""


@dataclass(frozen=True, kw_only=True)
class Combatant:
    """A fighter as it enters a fight: name, character and equipped cards in slot order."""

    name: str
    """Only for showing: several fighters may have the same."""
    character: Character
    weapons: tuple[WeaponCard, ...] = ()
    traits: tuple[TraitCard, ...] = ()
    id: str = ""
    """Tells the fighters of a fight apart, also in its timeline. Empty: the name."""
    support: bool = False
    """Fights along, but doesn't keep their side in the fight: when all others on it are dead,
    it has lost."""

    def __post_init__(self) -> None:
        if not self.id:
            object.__setattr__(self, "id", self.name)  # the dataclass is frozen


@dataclass(frozen=True, kw_only=True)
class Join:
    """Recorded input: a fighter entered the running fight."""

    t: float
    """Seconds of combat time."""
    fighter: Combatant
    side: int


type CombatInput = Join
"""Something from outside that changed a running fight. A union, once there are more."""


def combatant(
    name: str,
    character: Character,
    loadout: Mapping[str, Sequence[str]],
    cards: Mapping[str, Card],
    *,
    id: str = "",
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
    return Combatant(
        id=id, name=name, character=character, weapons=tuple(weapons), traits=tuple(traits)
    )


def simulate(
    sides: Sequence[Sequence[Combatant]],
    rules: CombatRules,
    rng: random.Random,
    inputs: Sequence[CombatInput] = (),
) -> CombatResult:
    """Run a fight between ``sides`` (each a list of fighters) and return its result.
    ``inputs``: what changed it from outside, to rebuild a fight that ran step by step."""
    combat = Combat(sides, rules, rng)
    combat.replay(inputs)
    combat.advance(rules.time_limit)
    return combat.result()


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
class _Source:
    """A card whose rules can fire: a trait, or a weapon or character with a passive."""

    card: Card
    rules: tuple[TraitRule, ...]
    weapon: _Weapon | None = None
    """Set for a weapon's passive: that weapon."""
    burned: bool = False
    fires: Counter[int] = field(default_factory=Counter[int])
    """Rule index → how often it fired, for ``max_fires``."""


@dataclass(eq=False, kw_only=True)
class _Fighter:
    id: str
    name: str
    side: int
    character: Character
    weapons: list[_Weapon]
    sources: list[_Source]
    """In firing order: character, weapons, traits."""
    rank: int = 0
    """Position in the initiative order."""
    health: float = 0
    support: bool = False
    alive: bool = True
    falling: bool = False
    """Their ``lethal_damage`` rules are running, which decide whether they die."""
    blocking: bool = False
    """A ``block`` effect stops the hit being resolved right now."""
    modifiers: list[Modifier] = field(default_factory=list[Modifier])
    burned: list[str] = field(default_factory=list[str])
    targeting: list[SetTargetingEffect] = field(default_factory=list[SetTargetingEffect])
    """Active ``set_targeting`` effects; the last one counts."""
    last_target: str | None = None
    """Id of the fighter they attacked last."""
    damage_from: dict[str, float] = field(default_factory=dict[str, float])
    """Fighter id → health they took from this fighter."""


def _fighter(c: Combatant, side: int) -> _Fighter:
    weapons = [
        _Weapon(card=card, slot=slot, ammo=card.max_loaded_ammo or None)
        for slot, card in enumerate(c.weapons)
    ]
    sources = [
        _Source(card=c.character, rules=rules_of(c.character)),
        *(_Source(card=w.card, rules=rules_of(w.card), weapon=w) for w in weapons),
        *(_Source(card=card, rules=card.rules) for card in c.traits),
    ]
    return _Fighter(
        id=c.id,
        name=c.name,
        side=side,
        character=c.character,
        weapons=weapons,
        sources=sources,
        support=c.support,
    )


_TIMERS = 0  # phase of weapon timers and expiring modifiers: before actions at the same time
_ACTIONS = 1


class Combat:
    """A fight that runs step by step: :meth:`advance` it until it has ``ended``.

    From outside, use only :attr:`now`, :attr:`ended`, :attr:`inputs`, :meth:`advance`,
    :meth:`join`, :meth:`replay`, :meth:`take_events`, :meth:`health` and :meth:`result`.
    """

    def __init__(
        self, sides: Sequence[Sequence[Combatant]], rules: CombatRules, rng: random.Random
    ) -> None:
        """Start a fight between ``sides``, each a list of fighters."""
        if len(sides) < 2 or any(all(fighter.support for fighter in side) for side in sides):
            raise ValueError(
                "a fight needs at least two sides, each with a fighter who isn't only support"
            )
        ids = [fighter.id for side in sides for fighter in side]
        if len(set(ids)) != len(ids):
            raise ValueError(f"fighter ids must be unique: {ids}")
        self.rules = rules
        self.rng = rng
        self.now = 0.0
        """Seconds of combat time."""
        self.inputs: list[CombatInput] = []
        """What changed the fight from outside so far, in order."""
        self.side_count = len(sides)
        self.events: list[TimelineEvent] = []
        self.taken = 0
        """How many events :meth:`take_events` has handed out."""
        self.queue: list[tuple[float, int, int, int, Callable[[], None]]] = []
        self.sequence = 0
        self.winner: int | None = None
        self.ended = False
        self.reactions = 0
        """How many rules about damage are running, one inside the other."""
        self.landing = False
        """A shot is about to land, and does whatever happens before it."""
        self.fallen: set[str] = set()
        """Whose ``lethal_damage`` rules have fired since the first of these reactions."""
        self.fighters = [
            _fighter(c, side_index) for side_index, side in enumerate(sides) for c in side
        ]
        self._start()

    # --- Main loop ---

    def _start(self) -> None:
        initiative = list(self.fighters)
        self.rng.shuffle(initiative)
        for rank, fighter in enumerate(initiative):
            fighter.rank = rank
        for fighter in initiative:
            fighter.health = self.stat(fighter, "max_health")  # for set_health's cap
            self.fire(fighter, "combat_start")
        for fighter in self.fighters:
            fighter.health = self.stat(fighter, "max_health")
            self.wait(fighter, None)
        self.events.insert(
            0,
            CombatStarted(
                t=0,
                fighters=tuple(self.info(fighter) for fighter in self.fighters),
                initiative=tuple(fighter.id for fighter in initiative),
            ),
        )
        self.advance(0)

    def advance(self, to: float) -> None:
        """Run everything that happens up to and including the combat time ``to``.

        How a fight is cut into steps never changes it. Once the fight has ended, this does
        nothing.
        """
        if self.ended:
            return
        limit = self.rules.time_limit
        to = min(round(to, 6), limit) if to < limit else limit
        if to < self.now:
            raise ValueError(f"combat time can't go back from {self.now} to {to}")
        while self.queue and not self.ended and self.queue[0][0] <= to:
            self.now, _, _, _, run = heapq.heappop(self.queue)
            run()
        if self.ended:
            return
        self.now = to
        if to >= limit:
            self.end(self.rules.time_limit_winner, "time_limit")

    def join(self, fighter: Combatant, side: int) -> None:
        """A fighter enters the running fight now, with full health.

        Their own ``combat_start`` rules fire now; those of the others don't fire again. They
        are last in the initiative order.
        """
        if self.ended:
            raise ValueError("the fight is over")
        if not 0 <= side < self.side_count:
            raise ValueError(f"there is no side {side}")
        if any(f.id == fighter.id for f in self.fighters):
            raise ValueError(f"fighter {fighter.id!r} is already in the fight")
        self.inputs.append(Join(t=self.now, fighter=fighter, side=side))
        joined = _fighter(fighter, side)
        joined.rank = len(self.fighters)
        self.fighters.append(joined)
        position = len(self.events)
        joined.health = self.stat(joined, "max_health")  # for set_health's cap
        self.fire(joined, "combat_start")
        joined.health = self.stat(joined, "max_health")
        self.events.insert(position, FighterJoined(t=self.now, fighter=self.info(joined)))
        self.wait(joined, None)
        # What is due now happens before the next input, also when the fight is rebuilt.
        self.advance(self.now)

    def replay(self, inputs: Sequence[CombatInput]) -> None:
        """Apply the recorded ``inputs`` of an earlier fight, each at its time."""
        for entry in inputs:
            self.advance(entry.t)
            match entry:
                case Join():
                    self.join(entry.fighter, entry.side)

    def take_events(self) -> tuple[TimelineEvent, ...]:
        """The events since the last call."""
        new = tuple(self.events[self.taken :])
        self.taken = len(self.events)
        return new

    def health(self) -> dict[str, tuple[float, float]]:
        """Fighter id → health and max health now. Who has no health left is dead."""
        return {f.id: (f.health, self.stat(f, "max_health")) for f in self.fighters}

    def result(self) -> CombatResult:
        """The result, once the fight has ended."""
        if not self.ended:
            raise ValueError("the fight is still running")
        return CombatResult(
            winner=self.winner,
            duration=self.now,
            health={fighter.id: fighter.health for fighter in self.fighters},
            burned={fighter.id: tuple(fighter.burned) for fighter in self.fighters},
            timeline=tuple(self.events),
        )

    def end(self, winner: int | None, reason: EndReason) -> None:
        self.ended = True
        self.winner = winner
        self.emit(CombatEnded(t=self.now, winner=winner, reason=reason))

    def schedule(
        self, delay: float, phase: int, fighter: _Fighter, run: Callable[[], None]
    ) -> None:
        # Rounded so that 0.4 + 0.6 and 1.0 count as the same moment.
        time = round(self.now + delay, 6)
        self.sequence += 1
        heapq.heappush(self.queue, (time, phase, fighter.rank, self.sequence, run))

    def emit(self, event: TimelineEvent) -> None:
        self.events.append(event)

    def stat(
        self,
        fighter: _Fighter,
        stat: Stat,
        weapon: _Weapon | None = None,
        *,
        lasting: bool = False,
    ) -> float:
        """The stat's value now; ``lasting``: without modifiers that run out by themselves."""
        modifiers = fighter.modifiers
        if lasting:
            modifiers = [m for m in modifiers if m.until is None]
        card = weapon.card if weapon else None
        base = base_value(stat, fighter.character.stats, card)
        value = evaluate(stat, base, modifiers, card, weapon.slot if weapon else None)
        if stat == "action_rate":
            return max(value, self.rules.min_action_rate)
        return value

    def info(self, fighter: _Fighter) -> FighterInfo:
        return FighterInfo(
            id=fighter.id,
            name=fighter.name,
            side=fighter.side,
            character=fighter.character.id,
            max_health=self.stat(fighter, "max_health"),
            weapons=tuple(weapon.card.id for weapon in fighter.weapons),
            traits=tuple(
                source.card.id for source in fighter.sources if isinstance(source.card, TraitCard)
            ),
        )

    # --- The character loop ---

    def wait(self, fighter: _Fighter, weapon: _Weapon | None) -> None:
        """Schedule the next action. ``weapon``: the one just used, if any."""
        rate = self.stat(fighter, "action_rate", weapon)
        self.emit(
            Waiting(
                t=self.now,
                fighter=fighter.id,
                until=round(self.now + rate, 6),
                base_rate=fighter.character.stats.action_rate,
                lasting_rate=self.stat(fighter, "action_rate", weapon, lasting=True),
            )
        )
        self.schedule(rate, _ACTIONS, fighter, self.act(fighter))

    def act(self, fighter: _Fighter) -> Callable[[], None]:
        def run() -> None:
            if not fighter.alive:
                return
            weapon = next((w for w in fighter.weapons if w.state == "ready"), None)
            if weapon is not None:
                self.use_weapon(fighter, weapon)
            else:  # "do nothing", just wait again
                self.emit(Idled(t=self.now, fighter=fighter.id))
            if fighter.alive and not self.ended:
                self.wait(fighter, weapon)

        return run

    def use_weapon(self, fighter: _Fighter, weapon: _Weapon) -> None:
        """The steps of *Use weapon* from the design doc."""
        card = weapon.card
        self.fire(fighter, "before_attack", weapon)
        target = self.pick_target(fighter) if fighter.alive and not self.ended else None
        if target is None:
            return
        # 1. Check prerequisites: no ammo → straight to the end (reload).
        if weapon.ammo is not None and weapon.ammo <= 0:
            self.end_action(fighter, weapon)
            return
        fighter.last_target = target.id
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
            self.landing = True
            self.fire(target, "incoming_crit" if crit else "incoming_hit", weapon)
            self.landing = False
            if not target.alive:  # by their own rules: nobody left to hit
                self.check_end()
                if fighter.alive and not self.ended:
                    self.end_action(fighter, weapon)
                return
        blocked = hit and target.blocking
        if blocked:
            damage = 0.0
        self.emit(
            Attack(
                t=self.now,
                fighter=fighter.id,
                target=target.id,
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
            self.check_end()  # neither a hit nor a miss for anybody's traits
        elif hit:
            # 6. Apply damage.
            self.hurt(target, damage, by=fighter, weapon=weapon)
            self.check_end()
            self.fire(fighter, "hit", weapon)
            if crit:
                self.fire(fighter, "crit", weapon)
        else:
            self.fire(fighter, "miss", weapon)
        if self.ended or not fighter.alive:
            return
        # 7. End action: cycle, or reload when out of ammo.
        self.end_action(fighter, weapon)
        self.fire(fighter, "after_attack", weapon)

    def pick_target(self, attacker: _Fighter) -> _Fighter | None:
        """A random living enemy, see :mod:`.targeting`. ``None``: there is none."""
        enemies = self.targets(attacker, "enemies")
        if len(enemies) <= 1:  # nothing to roll
            return next(iter(enemies), None)
        candidates = [
            Candidate(
                threat=self.stat(enemy, "threat"),
                health=enemy.health / self.stat(enemy, "max_health"),
                damage_dealt=attacker.damage_from.get(enemy.id, 0),
                last_target=enemy.id == attacker.last_target,
            )
            for enemy in enemies
        ]
        targeting: Targeting = attacker.character.targeting
        if attacker.targeting:
            targeting = attacker.targeting[-1]
        return self.rng.choices(enemies, target_weights(candidates, targeting))[0]

    def hurt(
        self, target: _Fighter, amount: float, *, by: _Fighter, weapon: _Weapon | None = None
    ) -> None:
        """Take health and run what follows from it. ``weapon``: only for an attack. Call
        :meth:`check_end` once everybody hit at the same time has been hurt."""
        dealt = min(amount, target.health)
        target.damage_from[by.id] = target.damage_from.get(by.id, 0) + dealt
        target.health -= dealt
        if target.health > 0:
            if not self.reactions:
                self.fire(target, "damage_taken", weapon)
            return
        if target.falling:
            return  # hit again by what their own fall caused: decided when that is over
        if target.id not in self.fallen:
            target.falling = True
            self.fire(target, "lethal_damage", weapon)
            target.falling = False
        if target.health <= 0:
            target.alive = False
            self.emit(Died(t=self.now, fighter=target.id))

    def check_end(self) -> None:
        """End the fight if at most one side is left. Not during a reaction or before a shot
        lands: whoever is falling isn't dead yet, and may take the last enemy along."""
        if self.ended or self.reactions or self.landing:
            return
        standing = {f.side for f in self.fighters if f.alive and not f.support}
        if not standing:
            self.end(None, "no_survivors")
        elif len(standing) == 1:
            self.end(standing.pop(), "victory")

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
                fighter=fighter.id,
                weapon=weapon.card.id,
                slot=weapon.slot,
                until=round(self.now + reload_time, 6),
            )
        )

        def reloaded() -> None:
            weapon.ammo = weapon.card.max_loaded_ammo
            self.emit(
                Reloaded(t=self.now, fighter=fighter.id, weapon=weapon.card.id, slot=weapon.slot)
            )
            self.start_cycling(fighter, weapon)

        self.schedule(reload_time, _TIMERS, fighter, reloaded)

    def start_cycling(self, fighter: _Fighter, weapon: _Weapon) -> None:
        weapon.state = "cycling"

        def ready() -> None:
            weapon.state = "ready"

        cycle_time = self.stat(fighter, "cycle_time", weapon)
        self.emit(
            Cycling(
                t=self.now,
                fighter=fighter.id,
                weapon=weapon.card.id,
                slot=weapon.slot,
                until=round(self.now + cycle_time, 6),
            )
        )
        self.schedule(cycle_time, _TIMERS, fighter, ready)

    # --- Traits and passives ---

    def fire(self, owner: _Fighter, trigger: Trigger, weapon: _Weapon | None = None) -> None:
        """Run the owner's rules for ``trigger``, in the order of ``owner.sources``.
        ``weapon``: the one attacking, the owner's or the one the owner is attacked with."""
        if trigger not in REACTION_TRIGGERS:
            self.run_rules(owner, trigger, weapon)
            return
        if trigger == "lethal_damage":
            self.fallen.add(owner.id)
        self.reactions += 1
        self.run_rules(owner, trigger, weapon)
        self.reactions -= 1
        if not self.reactions:
            self.fallen.clear()

    def run_rules(self, owner: _Fighter, trigger: Trigger, weapon: _Weapon | None) -> None:
        weapon_type = weapon.card.weapon_type if weapon else None
        action_type = weapon.card.action_type if weapon else None
        for source in owner.sources:
            card = source.card
            if source.burned:
                continue
            if trigger == "lethal_damage" and owner.health > 0:
                break  # already saved by an earlier card: don't use up more
            if trigger in ("incoming_hit", "incoming_crit") and owner.blocking:
                break  # already blocked by an earlier card
            # A weapon's passive reacts to attacks with that weapon only, unless a rule opts out.
            other_weapon = (
                source.weapon is not None
                and trigger in OWN_ATTACK_TRIGGERS
                and weapon is not source.weapon
            )
            for index, rule in enumerate(source.rules):
                if self.ended or not owner.alive:  # through an effect of an earlier rule
                    return
                if rule.on != trigger or not rule.matches(weapon_type, action_type):
                    continue
                if other_weapon and not rule.any_weapon:
                    continue
                if rule.max_fires is not None and source.fires[index] >= rule.max_fires:
                    continue
                if rule.health_below is not None and (
                    owner.health >= self.stat(owner, "max_health") * rule.health_below / 100
                ):
                    continue
                source.fires[index] += 1
                self.emit(TraitFired(t=self.now, fighter=owner.id, card=card.id, trigger=trigger))
                burns = card.kind == "burn_trait"
                if burns:
                    source.burned = True
                    owner.burned.append(card.id)
                    self.emit(CardBurned(t=self.now, fighter=owner.id, card=card.id))
                for effect in rule.effects:
                    if not self.ended:
                        self.apply(owner, source, effect)
                if burns:
                    break

    def targets(self, owner: _Fighter, target: Target) -> list[_Fighter]:
        match target:
            case "self":
                return [owner] if owner.alive else []
            case "allies":
                return [
                    f for f in self.fighters if f.alive and f.side == owner.side and f is not owner
                ]
            case "enemies":
                return [f for f in self.fighters if f.alive and f.side != owner.side]
            case "all":
                return [f for f in self.fighters if f.alive]

    def apply(self, owner: _Fighter, source: _Source, effect: Effect) -> None:
        stack_source = (owner.id, source.weapon.slot) if source.weapon else None
        match effect:
            case ModifyEffect():
                for target in self.targets(owner, effect.target):
                    self.add_modifier(owner, target, source, effect)
            case ResetEffect():
                for target in self.targets(owner, effect.target):
                    removed = [
                        m
                        for m in target.modifiers
                        if m.stack == effect.stack and m.stack_source == stack_source
                    ]
                    if removed:
                        target.modifiers = [m for m in target.modifiers if m not in removed]
                        self.emit(
                            ModifierEnded(
                                t=self.now,
                                fighter=target.id,
                                card=removed[0].card,
                                stat=removed[0].stat,
                                reason="reset",
                                count=len(removed),
                            )
                        )
            case BlockEffect():
                owner.blocking = True
            case HealEffect():
                for target in self.targets(owner, effect.target):
                    self.heal(target, effect.amount, owner, source)
            case DamageEffect():
                for target in self.targets(owner, effect.target):
                    if not target.alive:  # died from what an earlier one's damage caused
                        continue
                    self.emit(
                        DamageDealt(
                            t=self.now,
                            fighter=target.id,
                            source=owner.id,
                            card=source.card.id,
                            damage=effect.amount,
                            health=max(target.health - effect.amount, 0),
                        )
                    )
                    self.hurt(target, effect.amount, by=owner)
                self.check_end()
            case SetTargetingEffect():
                self.set_targeting(owner, source, effect)
            case SetHealthEffect():
                if not owner.alive:
                    return
                owner.health = min(effect.health, self.stat(owner, "max_health"))
                self.emit(
                    HealthSet(
                        t=self.now, fighter=owner.id, card=source.card.id, health=owner.health
                    )
                )

    def heal(self, target: _Fighter, amount: float, owner: _Fighter, source: _Source) -> None:
        missing = self.stat(target, "max_health") - target.health
        if not target.alive or missing <= 0:
            return
        healed = min(amount, missing)
        target.health += healed
        self.emit(
            Healed(
                t=self.now,
                fighter=target.id,
                source=owner.id,
                card=source.card.id,
                amount=healed,
                health=target.health,
            )
        )

    def set_targeting(self, owner: _Fighter, source: _Source, effect: SetTargetingEffect) -> None:
        # A copy: the same effect can be active twice, and each has to end on its own.
        active = effect.model_copy()
        if effect.duration is None:
            owner.targeting.clear()  # those before it can't count again
        owner.targeting.append(active)
        until = None if effect.duration is None else round(self.now + effect.duration, 6)
        self.emit(
            TargetingSet(
                t=self.now,
                fighter=owner.id,
                card=source.card.id,
                prefer=effect.prefer,
                strength=effect.strength,
                until=until,
            )
        )
        if effect.duration is None:
            return

        def expire() -> None:
            left = [t for t in owner.targeting if t is not active]
            if len(left) == len(owner.targeting):
                return  # replaced meanwhile
            owner.targeting = left
            self.emit(
                TargetingEnded(
                    t=self.now, fighter=owner.id, card=source.card.id, prefer=effect.prefer
                )
            )

        self.schedule(effect.duration, _TIMERS, owner, expire)

    def add_modifier(
        self, owner: _Fighter, target: _Fighter, source: _Source, effect: ModifyEffect
    ) -> None:
        card = source.card
        slot = source.weapon.slot if source.weapon else None
        stack_source = (owner.id, slot) if slot is not None else None
        only_slot = None if effect.any_weapon else slot
        stacks = 1
        if effect.stack is not None:
            same = [
                m
                for m in target.modifiers
                if m.stack == effect.stack and m.stack_source == stack_source
            ]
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
            only_slot=only_slot,
            card=card.id,
            stack=effect.stack,
            stack_source=stack_source,
            until=until,
        )
        target.modifiers.append(modifier)
        self.emit(
            ModifierAdded(
                t=self.now,
                fighter=target.id,
                source=owner.id,
                card=card.id,
                stat=effect.stat,
                add=effect.add,
                multiply=effect.multiply,
                weapon_types=effect.weapon_types,
                action_types=effect.action_types,
                only_slot=only_slot,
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
                            fighter=target.id,
                            card=card.id,
                            stat=effect.stat,
                            reason="expired",
                        )
                    )

            self.schedule(effect.duration, _TIMERS, target, expire)
