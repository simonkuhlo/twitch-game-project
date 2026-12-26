"""The tests play with the demo collection of the sandbox, since no cards ship with the game."""

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from tg_feature_cards import CardsGame, feature
from tg_feature_cards.demo import FILES
from tg_feature_cards.domain import COLLECTIONS_FOLDER, Availability, Collection
from tg_feature_cards.settings import CardsRules
from tg_runtime import ConfigStore
from tg_runtime.settings import read_toml

DEMO = FILES / COLLECTIONS_FOLDER / "demo"


@pytest.fixture
def demo_game(tmp_path: Path) -> CardsGame:
    """The demo cards with the default rules, and with short ids (``longbow``): the rules
    don't care what an id looks like. Prefixed ids are covered by the tests that load the
    collection from its folder."""
    rules = feature.load(ConfigStore(tmp_path / "no-config", environ={})).settings
    demo = Collection.model_validate(read_toml(DEMO / "collection.toml"))
    return CardsGame(
        **{name: getattr(rules, name) for name in CardsRules.model_fields},
        rarities=demo.rarities,
        weapon_types=demo.weapon_types,
        action_types=demo.action_types,
        cards=demo.cards,
        packs=demo.packs,
        default_character="gunslinger",
    )


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    """A data folder with the demo collection."""
    shutil.copytree(DEMO, tmp_path / "data" / "cards" / "collections" / "demo")
    return tmp_path / "data"


@pytest.fixture
def environ() -> dict[str, str]:
    """Enables the demo collection, whatever a test's config file says."""
    return {"TGAME_FEATURES__CARDS__SETTINGS__COLLECTIONS": '["demo"]'}


type Restrict = Callable[[CardsGame, dict[str, Availability]], CardsGame]


@pytest.fixture
def restrict() -> Restrict:
    """The same game after an admin has restricted some cards (card id → availability)."""

    def changed(game: CardsGame, restricted: dict[str, Availability]) -> CardsGame:
        fields = {name: getattr(game, name) for name in CardsGame.model_fields}
        cards = tuple(
            card.model_copy(update={"availability": restricted.get(card.id, card.availability)})
            for card in game.cards
        )
        return CardsGame.model_validate(fields | {"cards": cards})

    return changed
