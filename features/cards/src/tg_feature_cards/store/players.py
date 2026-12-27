"""Players: who they are, which character they play, and giving them cards."""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

from tg_contracts import Viewer
from tg_feature_cards.domain import Card, Catalog, Loadout
from tg_feature_cards.store.cards import add_cards, append_to_loadout, inventory_of, loadout_of


def upsert_player(db: sqlite3.Connection, viewer: Viewer) -> None:
    """Create the player, or update their names (they can change on Twitch)."""
    db.execute(
        """
        INSERT INTO players (id, login, display_name) VALUES (?, ?, ?)
        ON CONFLICT (id) DO UPDATE SET login = excluded.login, display_name = excluded.display_name
        """,
        (viewer.id, viewer.login, viewer.display_name),
    )


def ensure_player(db: sqlite3.Connection, catalog: Catalog, viewer: Viewer, *, equip: bool) -> bool:
    """Make sure the player exists. New players get ``starter_cards`` once.

    Returns ``True`` when a new player row was created. Starter cards are granted in the
    same transaction; with ``equip`` they are also put into free slots of the active
    character, like cards from a pack.
    """
    exists = db.execute("SELECT 1 FROM players WHERE id = ?", (viewer.id,)).fetchone() is not None
    upsert_player(db, viewer)
    if exists or not catalog.starter_cards:
        return False
    cards = [
        catalog.card_by_id[card_id]
        for card_id, count in catalog.starter_cards.items()
        for _ in range(count)
    ]
    add_cards(db, viewer.id, [card.id for card in cards])
    if equip:
        owned = inventory_of(db, viewer.id)
        character = catalog.active_character(active_character_id(db, viewer.id), owned)
        loadout = catalog.player_loadout(character, loadout_of(db, viewer.id, character.id))
        for slot, card_id in catalog.equip_new(character, loadout, owned, cards):
            append_to_loadout(db, viewer.id, character.id, slot, card_id)
    return True


def receive_cards(
    db: sqlite3.Connection,
    catalog: Catalog,
    viewer: Viewer,
    cards: Sequence[Card],
    *,
    equip: bool,
) -> list[tuple[str, str]]:
    """Give ``viewer`` the ``cards``, and with ``equip`` put them into free slots of their
    active character. Returns the ``(slot group, card id)`` pairs that were equipped."""
    ensure_player(db, catalog, viewer, equip=equip)
    add_cards(db, viewer.id, [card.id for card in cards])
    if not equip:
        return []
    owned = inventory_of(db, viewer.id)
    character = catalog.active_character(active_character_id(db, viewer.id), owned)
    loadout = catalog.player_loadout(character, loadout_of(db, viewer.id, character.id))
    added = catalog.equip_new(character, loadout, owned, cards)
    for slot, card_id in added:
        append_to_loadout(db, viewer.id, character.id, slot, card_id)
    return added


def reset_cards(db: sqlite3.Connection, player_id: str) -> None:
    """Take away every card and loadout, and forget the chosen character. Duels and
    boss fights stay."""
    db.execute("DELETE FROM loadouts WHERE player_id = ?", (player_id,))
    db.execute("DELETE FROM inventory WHERE player_id = ?", (player_id,))
    db.execute("UPDATE players SET character = NULL WHERE id = ?", (player_id,))


def active_character_id(db: sqlite3.Connection, player_id: str) -> str | None:
    """The chosen character's id; ``None`` if the player never chose (or doesn't exist).

    The choice is kept even when the player no longer owns that character card; use
    :func:`player_view` for the character they actually play."""
    row: tuple[str | None] | None = db.execute(
        "SELECT character FROM players WHERE id = ?", (player_id,)
    ).fetchone()
    return None if row is None else row[0]


def set_active_character(db: sqlite3.Connection, player_id: str, character_id: str) -> None:
    db.execute("UPDATE players SET character = ? WHERE id = ?", (character_id, player_id))


def player_view(
    db: sqlite3.Connection, catalog: Catalog, player_id: str
) -> tuple[dict[str, int], str, Loadout]:
    """What a player has: cards owned, active character id and its (cleaned) loadout.

    The active character is the chosen one while the player may play it (see
    :meth:`~tg_feature_cards.domain.Catalog.active_character`), else the default."""
    owned = inventory_of(db, player_id)
    character = catalog.active_character(active_character_id(db, player_id), owned)
    loadout = catalog.player_loadout(character, loadout_of(db, player_id, character.id))
    return owned, character.id, loadout


def player_by_id(db: sqlite3.Connection, player_id: str) -> Viewer | None:
    row: tuple[str, str, str] | None = db.execute(
        "SELECT id, login, display_name FROM players WHERE id = ?", (player_id,)
    ).fetchone()
    return None if row is None else Viewer(id=row[0], login=row[1], display_name=row[2])


def player_by_login(db: sqlite3.Connection, login: str) -> tuple[str, str] | None:
    """``(id, display name)`` of the player with this Twitch login (any case), if known."""
    row: tuple[str, str] | None = db.execute(
        "SELECT id, display_name FROM players WHERE login = ? COLLATE NOCASE", (login,)
    ).fetchone()
    return row


@dataclass(frozen=True, kw_only=True)
class PlayerSummary:
    player: Viewer
    owned: int
    """Cards, every copy counted."""
    wins: int
    losses: int


def find_players(db: sqlite3.Connection, query: str) -> list[PlayerSummary]:
    """Players whose login or display name contains ``query`` (any case), by name."""
    pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows: list[tuple[str, str, str, int, int, int]] = db.execute(
        """
        WITH owned AS (SELECT player_id, SUM(count) AS cards FROM inventory GROUP BY player_id),
        sides AS (
            SELECT player_a AS id, winner FROM duels UNION ALL SELECT player_b, winner FROM duels
        ),
        results AS (
            SELECT id, COUNT(CASE WHEN winner = id THEN 1 END) AS wins,
                   COUNT(CASE WHEN winner != id THEN 1 END) AS losses
            FROM sides GROUP BY id
        )
        SELECT p.id, p.login, p.display_name,
               COALESCE(o.cards, 0), COALESCE(r.wins, 0), COALESCE(r.losses, 0)
        FROM players p
        LEFT JOIN owned o ON o.player_id = p.id
        LEFT JOIN results r ON r.id = p.id
        WHERE p.login LIKE ?1 ESCAPE '\\' OR p.display_name LIKE ?1 ESCAPE '\\'
        ORDER BY p.display_name COLLATE NOCASE
        """,
        (pattern,),
    ).fetchall()
    return [
        PlayerSummary(
            player=Viewer(id=i, login=login, display_name=name),
            owned=owned,
            wins=wins,
            losses=losses,
        )
        for i, login, name, owned, wins, losses in rows
    ]
