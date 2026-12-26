"""Balancing: many duels between loadouts, with the shipped catalog."""

import random

import pytest

from tg_feature_cards import CardsGame
from tg_feature_cards.domain.balance import Contender, balance, build_fighter, equip, random_loadout


@pytest.fixture
def settings(demo_game: CardsGame) -> CardsGame:
    return demo_game


STRONG = Contender("Strong", "gunslinger", {"weapons": ["golden_revolver"]})
WEAK = Contender("Weak", "gunslinger", {"weapons": ["pocket_pistol"]})
MID = Contender("Mid", "sharpshooter", {"weapons": ["hunting_rifle"]})


def test_equip_places_cards_like_auto_equip(settings: CardsGame):
    assert equip(settings, "gunslinger", ["longbow", "fanning"]) == {
        "weapons": ["longbow"],
        "passives": ["fanning"],
    }
    with pytest.raises(ValueError, match="no character"):
        equip(settings, "nobody", [])
    with pytest.raises(ValueError, match="unknown cards"):
        equip(settings, "gunslinger", ["nope"])


def test_random_loadouts_fit_and_have_a_weapon(settings: CardsGame):
    picked = [random_loadout(settings, random.Random(seed)) for seed in range(200)]
    sizes: set[int] = set()
    for character, loadout in picked:
        build_fighter(settings, character, loadout, "A")  # raises if it isn't possible
        cards = [card_id for ids in loadout.values() for card_id in ids]
        assert any(settings.card_by_id[card_id].kind == "weapon" for card_id in cards)
        assert len(set(cards)) == len(cards)
        sizes.add(len(cards))
    assert {character for character, _ in picked} == {c.id for c in settings.characters}
    assert len(sizes) > 3, "some carry little, some a lot"


def test_matrix_is_mirrored_and_counts_every_duel(settings: CardsGame):
    report = balance(settings, settings.combat, [STRONG, WEAK, MID], runs=40, seed=3)
    assert report.names == ("Strong", "Weak", "Mid")
    for i in range(3):
        assert report.matchups[i][i] is None
        for j in range(3):
            cell = report.matchups[i][j]
            if cell is None:
                continue
            assert cell.runs == 40
            mirror = report.matchups[j][i]
            assert mirror is not None
            assert (mirror.wins, mirror.losses, mirror.draws) == (
                cell.losses,
                cell.wins,
                cell.draws,
            )
    strong_vs_weak = report.matchups[0][1]
    assert strong_vs_weak is not None
    assert strong_vs_weak.wins > strong_vs_weak.losses
    assert report.overall(0).runs == 80


def test_same_seed_same_report(settings: CardsGame):
    first = balance(settings, settings.combat, [STRONG, WEAK], runs=20, seed=9)
    again = balance(settings, settings.combat, [STRONG, WEAK], runs=20, seed=9)
    assert first == again


def test_sides_alternate_so_mirror_matches_are_even(settings: CardsGame):
    twin = Contender("Twin", STRONG.character, STRONG.loadout)
    report = balance(settings, settings.combat, [STRONG, twin], runs=200, seed=1)
    cell = report.matchups[0][1]
    assert cell is not None
    assert abs(cell.wins - cell.losses) < 60


def test_bad_input_names_the_contender(settings: CardsGame):
    with pytest.raises(ValueError, match="Broken: There is no card 'x'"):
        balance(
            settings,
            settings.combat,
            [STRONG, Contender("Broken", "gunslinger", {"weapons": ["x"]})],
            runs=1,
            seed=0,
        )
    with pytest.raises(ValueError, match="unique"):
        balance(settings, settings.combat, [STRONG, STRONG], runs=1, seed=0)
    with pytest.raises(ValueError, match="two contenders"):
        balance(settings, settings.combat, [STRONG], runs=1, seed=0)
