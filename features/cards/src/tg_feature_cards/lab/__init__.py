"""The combat lab: shows fights like the combat overlay does, to choose what they look like, and
saves that to the game's settings.

A small web page on its own local server, not part of the running game::

    uv run tgame-combat-lab

- :mod:`~tg_feature_cards.lab.fights`: the fights to look at.
- :mod:`~tg_feature_cards.lab.server`: the page and its API. Fights go through the real
  ``combat_overlay/replay.py``, and the page draws them with the overlay's own scripts.
- :mod:`~tg_feature_cards.lab.saving`: writes to ``config/features/cards.toml``.
"""
