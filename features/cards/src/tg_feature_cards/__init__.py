"""Cards: viewers open packs, collect cards and equip them on their character.

Everything the card game needs lives in this package: the rules (``domain/``, no IO), the
database (``store.py``), the action handlers and settings (``feature.py``), chat texts
(``chat.py``), ``defaults.toml`` and the overlay templates and images in ``assets/``.
"""

from pathlib import Path

from tg_feature_cards.feature import CardsSettings, setup, validate
from tg_runtime import FeatureDefinition

feature = FeatureDefinition(
    key="cards",
    root=Path(__file__).parent,
    settings_model=CardsSettings,
    setup=setup,
    validate=validate,
)

__all__ = ["CardsSettings", "feature"]
