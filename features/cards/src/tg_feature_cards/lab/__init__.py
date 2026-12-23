"""The combat lab: designs what the duel replay looks like and exports it for the game.

A small web page on its own local server, not part of the running game::

    uv run tgame-combat-lab

- ``look/``: the template of the ``duel`` cue in parts, one file per choice.
- :mod:`~tg_feature_cards.lab.look`: puts the chosen parts together to one template.
- :mod:`~tg_feature_cards.lab.fights`: the fights to look at.
- :mod:`~tg_feature_cards.lab.server`: the page and its API. Fights go through the real
  ``replay.py``, and the page renders them with the overlay's template engine.
"""
