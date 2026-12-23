"""Cards: viewers open packs, collect cards and equip them on their character.

Everything the card game needs lives in this package, except the cards: those are collections
in the data folder (``library.py``). Here are the rules (``domain/``, no IO), the
database (``store.py``), the action handlers and settings (``feature.py``), chat texts
(``chat.py``), ``defaults.toml`` and the overlay templates and images in ``assets/``.
"""

from pathlib import Path

from tg_feature_cards.domain import COLLECTIONS_FOLDER
from tg_feature_cards.feature import setup, validate
from tg_feature_cards.settings import CardsGame, CardsSettings
from tg_runtime import FeatureDefinition

feature = FeatureDefinition(
    key="cards",
    root=Path(__file__).parent,
    settings_model=CardsSettings,
    setup=setup,
    validate=validate,
    served_folders=(COLLECTIONS_FOLDER,),
)

__all__ = ["CardsGame", "CardsSettings", "feature"]
