"""Balancing: many duels between loadouts, with the shipped catalog."""

from pathlib import Path

import pytest

from tg_feature_cards import CardsSettings, feature
from tg_feature_cards.domain.balance import Contender, balance, equip
from tg_runtime import ConfigStore


@pytest.fixture
def settings(tmp_path: Path) -> CardsSettings:
    return feature.load(ConfigStore(tmp_path, environ={})).settings


STRONG = Contender("Strong", "gunslinger", ("golden_revolver",))
WEAK = Contender("Weak", "gunslinger", ("pocket_pistol",))
MID = Contender("Mid", "sharpshooter", ("hunting_rifle",))


def test_equip_places_cards_like_auto_equip(settings: CardsSettings):
    assert equip(settings, "gunslinger", ["longbow", "fanning"]) == {
        "weapons": ["longbow"],
        "traits": ["fanning"],
    }
    with pytest.raises(ValueError, match="no character"):
        equip(settings, "nobody", [])
    with pytest.raises(ValueError, match="unknown cards"):
        equip(settings, "gunslinger", ["nope"])


def test_matrix_is_mirrored_and_counts_every_duel(settings: CardsSettings):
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


def test_same_seed_same_report(settings: CardsSettings):
    first = balance(settings, settings.combat, [STRONG, WEAK], runs=20, seed=9)
    again = balance(settings, settings.combat, [STRONG, WEAK], runs=20, seed=9)
    assert first == again


def test_sides_alternate_so_mirror_matches_are_even(settings: CardsSettings):
    twin = Contender("Twin", STRONG.character, STRONG.cards)
    report = balance(settings, settings.combat, [STRONG, twin], runs=200, seed=1)
    cell = report.matchups[0][1]
    assert cell is not None
    assert abs(cell.wins - cell.losses) < 60


def test_bad_input_names_the_contender(settings: CardsSettings):
    with pytest.raises(ValueError, match="Broken: unknown cards"):
        balance(
            settings,
            settings.combat,
            [STRONG, Contender("Broken", "gunslinger", ("x",))],
            runs=1,
            seed=0,
        )
    with pytest.raises(ValueError, match="unique"):
        balance(settings, settings.combat, [STRONG, STRONG], runs=1, seed=0)
    with pytest.raises(ValueError, match="two contenders"):
        balance(settings, settings.combat, [STRONG], runs=1, seed=0)
