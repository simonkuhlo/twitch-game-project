"""Looter: viewers open chests and collect items.

Everything the looter needs lives in this package: its settings model, action handlers,
``defaults.toml`` and the overlay templates and images in ``assets/``.
"""

from pathlib import Path

from tg_feature_looter.feature import LooterSettings, setup
from tg_runtime import FeatureDefinition

feature = FeatureDefinition(
    key="looter",
    root=Path(__file__).parent,
    settings_model=LooterSettings,
    setup=setup,
)

__all__ = ["LooterSettings", "feature"]
