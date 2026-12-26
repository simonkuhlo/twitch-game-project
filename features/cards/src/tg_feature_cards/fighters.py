"""Players as they would fight right now: read from the database, on its thread."""

import sqlite3

from tg_contracts import Viewer
from tg_feature_cards import store
from tg_feature_cards.domain import Catalog
from tg_feature_cards.domain.combat import Combatant, combatant


def read_fighter(db: sqlite3.Connection, catalog: Catalog, player_id: str, name: str) -> Combatant:
    """A known player with their active character and its loadout. Their id is the player's."""
    _, character_id, loadout = store.player_view(db, catalog, player_id)
    character = catalog.character(character_id)
    return combatant(name, character, loadout, catalog.card_by_id, id=player_id)


def read_viewer(
    db: sqlite3.Connection, catalog: Catalog, viewer: Viewer, *, equip: bool
) -> Combatant:
    """The same for a viewer who may be new; new players get their starter cards."""
    store.ensure_player(db, catalog, viewer, equip=equip)
    return read_fighter(db, catalog, viewer.id, viewer.display_name)
