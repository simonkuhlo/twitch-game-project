"""The feature's database (``data/cards.sqlite3``): players, their cards and loadouts,
duels and boss fights.

These functions take a ``sqlite3.Connection`` and run on the storage thread, via
``storage.run(...)``; each such call is one transaction. See :mod:`tg_runtime.storage`.

Cards, characters and slot groups are stored by id only. The collections say what
they are, so renaming a card changes it everywhere. Rows that refer to something no longer
in the catalog, or to a card players can't use any more, are kept, but ignored (see
:meth:`~tg_feature_cards.domain.Catalog.player_loadout`).

Every topic has its module here; the rest of the feature uses them all as ``store.<name>``.
"""

from tg_feature_cards.store.boss_fights import (
    BossFightEntry,
    BossFighterRecord,
    BossFightOutcome,
    BossFightRecord,
    boss_fights_of,
    boss_setup,
    delete_boss_fights,
    record_boss_fight,
    save_boss_setup,
)
from tg_feature_cards.store.cards import (
    add_cards,
    append_to_loadout,
    consume_cards,
    inventory_of,
    loadout_of,
    owned_totals,
    replace_loadout,
    set_card_count,
)
from tg_feature_cards.store.duels import (
    DuelEntry,
    DuelRecord,
    DuelStats,
    delete_duels,
    duel_stats,
    duels_of,
    leaderboard,
    record_duel,
)
from tg_feature_cards.store.migrations import (
    MIGRATIONS,
    adopt_ids,
)
from tg_feature_cards.store.players import (
    PlayerSummary,
    active_character_id,
    ensure_player,
    find_players,
    player_by_id,
    player_by_login,
    player_view,
    receive_cards,
    reset_cards,
    set_active_character,
    upsert_player,
)

__all__ = [
    "MIGRATIONS",
    "BossFightEntry",
    "BossFightOutcome",
    "BossFightRecord",
    "BossFighterRecord",
    "DuelEntry",
    "DuelRecord",
    "DuelStats",
    "PlayerSummary",
    "active_character_id",
    "add_cards",
    "adopt_ids",
    "append_to_loadout",
    "boss_fights_of",
    "boss_setup",
    "consume_cards",
    "delete_boss_fights",
    "delete_duels",
    "duel_stats",
    "duels_of",
    "ensure_player",
    "find_players",
    "inventory_of",
    "leaderboard",
    "loadout_of",
    "owned_totals",
    "player_by_id",
    "player_by_login",
    "player_view",
    "receive_cards",
    "record_boss_fight",
    "record_duel",
    "replace_loadout",
    "reset_cards",
    "save_boss_setup",
    "set_active_character",
    "set_card_count",
    "upsert_player",
]
