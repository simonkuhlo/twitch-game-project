"""Cards: viewers open packs, collect cards and equip them on their character.

Everything the card game needs lives in this package, except the cards: those are collections
in the data folder (``collections/``). Here are the rules (``domain/``, no IO), the database
(``store.py``), the settings (``settings.py``), the action handlers (``feature.py``), duels
(``duels/``), the admin area (``admin/``), chat texts (``chat.py``), ``defaults.toml``, the
overlay templates and images in ``assets/``, and demo data for a sandbox (``demo/``).
"""

from pathlib import Path

from tg_feature_cards.demo import demo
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
    demo=demo,
)

__all__ = ["CardsGame", "CardsSettings", "feature"]
