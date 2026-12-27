"""``tgame-duel``: simulate duels between two loadouts from the command line.

Uses the enabled collections (in ``data/cards/collections/``), the combat rules in config
and the combat engine, without the rest of the system::

    uv run tgame-duel western/gunslinger:western/colt western/sharpshooter:western/rifle
    uv run tgame-duel <fighter> <fighter> --runs 1000 --seed 1

A fighter is ``<character>:<card>,<card>,...``; the cards go into the character's slot
groups like auto-equip does (first group with room that accepts the kind).
"""

import argparse
import random
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from tg_feature_cards.domain import Card, Catalog, effect_name
from tg_feature_cards.domain.balance import build_fighter, equip
from tg_feature_cards.domain.combat import (
    ActionUsed,
    Attack,
    CardBurned,
    Combatant,
    CombatEnded,
    CombatResult,
    CombatRules,
    CombatStarted,
    Cycling,
    DamageDealt,
    Died,
    FighterJoined,
    Healed,
    HealthCapped,
    HealthSet,
    Idled,
    ModifierAdded,
    ModifierEnded,
    Reloaded,
    Reloading,
    RuleFired,
    TargetingEnded,
    TargetingSet,
    TimelineEvent,
    UsedUp,
    Waiting,
    simulate,
)
from tg_runtime import ConfigError, ConfigStore


def parse_fighter(spec: str, name: str, catalog: Catalog) -> Combatant:
    """``western/gunslinger:western/colt`` → a fighter. Raises ``ValueError`` if it can't."""
    character_id, _, card_list = spec.partition(":")
    card_ids = [card_id for card_id in card_list.split(",") if card_id]
    return build_fighter(catalog, character_id, equip(catalog, character_id, card_ids), name)


def fighter_names(specs: Sequence[str], catalog: Catalog) -> list[str]:
    """The characters' names, numbered if the same character fights itself."""
    names = [catalog.character(spec.partition(":")[0]).name for spec in specs]
    if len(set(names)) < len(names):
        return [f"{name} {index + 1}" for index, name in enumerate(names)]
    return names


def format_event(event: TimelineEvent, cards: dict[str, Card]) -> str:
    """One timeline line for people: time, then what happened."""

    def name(card_id: str) -> str:
        card = cards.get(card_id)
        return card.name if card else card_id

    def effect(card_id: str) -> str:
        card = cards.get(card_id)
        # An action card's own effects and those of its passive look the same here.
        return effect_name(card) if card and card.kind != "action" else name(card_id)

    match event:
        case CombatStarted():
            fighters = "; ".join(
                f"{f.name} (side {f.side}, {f.max_health:g} HP): "
                + ", ".join(name(card_id) for card_id in (*f.action_cards, *f.passives))
                for f in event.fighters
            )
            text = f"Fight! {fighters}. Initiative: {', '.join(event.initiative)}"
        case FighterJoined():
            text = f"{event.fighter.name} joins side {event.fighter.side}"
        case Waiting():
            text = f"{event.fighter}: acts next at {event.until:.2f}s"
        case Idled():
            text = f"{event.fighter}: no action card is ready"
        case RuleFired():
            fired = effect_name(cards[event.card]) if event.card in cards else event.card
            text = f"{event.fighter}: {fired} fires ({event.trigger})"
        case ModifierAdded():
            change = " ".join(
                part
                for part in (
                    f"{event.add:+g}" if event.add else "",
                    f"x{event.multiply:g}" if event.multiply != 1 else "",
                )
                if part
            )
            until = f" until {event.until:.2f}s" if event.until is not None else ""
            stacks = f" ({event.stacks} stacks)" if event.stacks > 1 else ""
            only = "/".join((*event.weapon_types, *event.fire_modes))
            only = f" for {only}" if only else ""
            if event.only_slot is not None:
                only += f" (action card {event.only_slot + 1} only)"
            text = f"{event.fighter}: {event.stat} {change}{only}{until}{stacks}"
        case ModifierEnded():
            text = f"{event.fighter}: {effect(event.card)} {event.stat} ended ({event.reason})"
        case Attack():
            if not event.hit:
                outcome = "miss"
            elif event.blocked:
                outcome = "blocked"
            else:
                crit = " CRIT" if event.crit else ""
                outcome = (
                    f"hit{crit} {event.damage:.1f}, {event.target} at {event.target_health:.1f}"
                )
            ammo = f", ammo {event.ammo}" if event.ammo is not None else ""
            text = (
                f"{event.fighter} -> {event.target} with {name(event.weapon)} "
                f"({event.hit_chance:.0f}%): {outcome}{ammo}"
            )
        case ActionUsed():
            text = f"{event.fighter} uses {name(event.card)}"
        case UsedUp():
            text = f"{event.fighter}: {name(event.card)} can't be used any more"
        case Cycling():
            text = f"{event.fighter}: {name(event.card)} cycling until {event.until:.2f}s"
        case Reloading():
            text = f"{event.fighter}: {name(event.weapon)} reloading until {event.until:.2f}s"
        case Reloaded():
            text = f"{event.fighter}: {name(event.weapon)} reloaded"
        case HealthSet():
            text = f"{event.fighter}: health set to {event.health:g} by {effect(event.card)}"
        case HealthCapped():
            text = f"{event.fighter}: health limited to {event.health:g}, their max health"
        case Healed():
            by = f"{event.source}'s {effect(event.card)}"
            text = f"{event.fighter}: healed {event.amount:g} to {event.health:g} by {by}"
        case DamageDealt():
            by = f"{event.source}'s {effect(event.card)}"
            text = f"{event.fighter}: {event.damage:g} damage, at {event.health:g}, by {by}"
        case TargetingSet():
            until = f" until {event.until:.2f}s" if event.until is not None else ""
            text = f"{event.fighter}: prefers {event.prefer} x{event.strength:g}{until}"
        case TargetingEnded():
            text = f"{event.fighter}: {effect(event.card)} {event.prefer} ended"
        case CardBurned():
            text = f"{event.fighter}: {name(event.card)} is used up"
        case Died():
            text = f"{event.fighter} dies"
        case CombatEnded():
            outcome = "draw" if event.winner is None else f"side {event.winner} wins"
            text = f"Fight over ({event.reason}): {outcome}"
    return f"{event.t:7.2f}s  {text}"


def summary(results: Sequence[CombatResult], names: Sequence[str]) -> str:
    wins = Counter(result.winner for result in results)
    total = len(results)
    lines = [f"{total} duels:"]
    for side, name in enumerate(names):
        lines.append(f"  {name}: {wins[side]} wins ({wins[side] / total:.1%})")
    lines.append(f"  Draws: {wins[None]} ({wins[None] / total:.1%})")
    average = sum(result.duration for result in results) / total
    lines.append(f"  Average length: {average:.1f}s")
    burned = Counter(card for r in results for cards in r.burned.values() for card in cards)
    if burned:
        used = ", ".join(f"{card} {count}x" for card, count in burned.most_common())
        lines.append(f"  Consumables used up: {used}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    # Imported here: the feature package imports FastAPI etc., not needed for parsing --help.
    from tg_feature_cards import feature
    from tg_feature_cards.collections.library import assemble_feature

    parser = argparse.ArgumentParser(
        prog="tgame-duel",
        description="Simulate duels between two loadouts with the enabled card collections.",
    )
    parser.add_argument("fighters", nargs=2, metavar="FIGHTER", help="<character>:<card>,...")
    parser.add_argument("--seed", type=int, help="random seed (default: a random one)")
    parser.add_argument("--runs", type=int, default=1, help="duels to simulate (default 1)")
    parser.add_argument("--config", type=Path, default=Path("config"), help="config folder")
    parser.add_argument("--data", type=Path, default=Path("data"), help="data folder")
    args = parser.parse_args(argv)
    runs: int = args.runs
    if runs < 1:
        parser.error("--runs must be at least 1")
    seed: int = args.seed if args.seed is not None else random.randrange(1_000_000)
    try:
        loaded = feature.load(ConfigStore(args.config), data_dir=args.data)
        settings = assemble_feature(loaded).game
    except ConfigError as error:
        print(error, file=sys.stderr)
        return 2
    if settings is None:
        print("No enabled collection has a character: nothing to simulate.", file=sys.stderr)
        return 2
    specs: list[str] = args.fighters
    names = fighter_names(specs, settings)
    try:
        fighters = [parse_fighter(s, n, settings) for s, n in zip(specs, names, strict=True)]
    except ValueError as error:
        parser.error(str(error))
    rules: CombatRules = settings.combat
    results = [
        simulate([[fighters[0]], [fighters[1]]], rules, random.Random(seed + run))
        for run in range(runs)
    ]
    if runs == 1:
        for event in results[0].timeline:
            print(format_event(event, settings.card_by_id))
        print(f"(seed {seed})")
    else:
        print(summary(results, names))
        print(f"(seeds {seed}-{seed + runs - 1})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
