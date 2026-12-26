"""The cards feature's part of the admin area, served under ``/f/cards/api/admin/``.

The game host lets only admins reach these routes. Those below ``/players`` work on one
player, by id (``404`` if the feature has never seen them); changes answer with the player's new
:class:`AdminPlayerData`.

- ``GET    /players/{id}``                     everything the tabs show
- ``PUT    /players/{id}/cards/{card}``        ``{"count": n}``: own exactly n copies (0: none)
- ``POST   /players/{id}/packs/{pack}``        open a pack for them (no overlay, no chat)
- ``PUT    /players/{id}/character``           ``{"character": id}``: the active character
  (``422`` if the player doesn't own it; the default character is always allowed)
- ``PUT    /players/{id}/loadout/{character}`` ``{"slots": {...}}``: a whole loadout,
  checked like the player page does (``422`` with the problems)
- ``DELETE /players/{id}/cards``               take every card and loadout away
- ``DELETE /players/{id}/duels/{duel}``        forget one duel (both players' stats change)
- ``DELETE /players/{id}/duels``               forget all their duels
- ``DELETE /players/{id}/boss_fights/{fight}`` forget that they took part in this boss fight
- ``DELETE /players/{id}/boss_fights``         the same for all of them
- ``GET    /boss_fight``                       the boss fight as it is now
- ``GET    /boss_fight/setup``                 who fights in the next one
- ``PUT    /boss_fight/setup``                 change that
- ``POST   /boss_fight/{command}``             ``open``, ``start``, ``pause``, ``resume`` or
  ``cancel`` it (``409`` if that isn't possible now)
- ``GET    /catalog``                          characters and equipable cards, for loadouts
- ``POST   /balance``                          simulate every pair of loadouts (see
  :class:`BalanceRequest`); ``422`` if a loadout can't be built or it's too many duels
- ``POST   /simulate/pack``                    play the pack opening cue; nobody gets cards
- ``POST   /simulate/duel``                    play a test duel's replay (see
  :class:`DuelPreviewRequest`); nothing is recorded
- ``GET    /simulate/fighters?count=n``        random characters with cards that fit them
- ``GET    /simulate/replay``                  the replay settings and their schema
- ``PUT    /simulate/replay``                  save them through the manager
"""

import random

from fastapi import APIRouter

from tg_feature_cards.admin.balancing import add_balancing_routes
from tg_feature_cards.admin.boss_fight import add_boss_fight_routes
from tg_feature_cards.admin.catalog import add_catalog_routes
from tg_feature_cards.admin.players import add_player_routes
from tg_feature_cards.admin.simulators import DuelPreviewer, PackPreviewer, add_simulator_routes
from tg_feature_cards.bosses.fight import BossFights
from tg_feature_cards.saving import SettingsAccess
from tg_feature_cards.settings import CardsGame
from tg_runtime import FeatureStorage


def admin_router(
    settings: CardsGame,
    storage: FeatureStorage,
    rng: random.Random,
    *,
    preview_pack: PackPreviewer | None = None,
    preview_duel: DuelPreviewer | None = None,
    access: SettingsAccess | None = None,
    boss_fights: BossFights | None = None,
) -> APIRouter:
    router = APIRouter()
    add_player_routes(router, settings, storage, rng)
    add_catalog_routes(router, settings)
    add_balancing_routes(router, settings, rng)
    add_simulator_routes(
        router,
        settings,
        rng,
        preview_pack=preview_pack,
        preview_duel=preview_duel,
        access=access,
    )
    if boss_fights is not None:
        add_boss_fight_routes(router, boss_fights, max_allies=settings.boss_fight.max_allies)
    return router


__all__ = ["admin_router"]
