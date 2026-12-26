"""The action handlers, and what the feature gives the game host: the Twitch-facing side of the
card game."""

import logging
import random
import sqlite3
from collections.abc import Sequence
from functools import partial
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import JsonValue

from tg_contracts import ActionTriggered, CompleteRedemption, SendChatMessage
from tg_feature_cards import store
from tg_feature_cards.admin import admin_router
from tg_feature_cards.bosses.fight import JOIN, OPEN, setup_boss_fights
from tg_feature_cards.chat import format_loadout, format_player_page, format_player_page_unavailable
from tg_feature_cards.collections.api import collections_router
from tg_feature_cards.collections.library import Assembled, CollectionLibrary, assemble_feature
from tg_feature_cards.collections.rewards import OPEN_PACK, packs_without_trigger
from tg_feature_cards.domain import Card, Pack, roll_pack
from tg_feature_cards.domain.combat import Combatant, CombatResult
from tg_feature_cards.duels.replay import ReplaySettings, replay_data
from tg_feature_cards.duels.stream import setup_duels
from tg_feature_cards.player_api import player_router
from tg_feature_cards.reveal import reveal_data
from tg_feature_cards.settings import CardsSettings
from tg_runtime import (
    CurrentViewer,
    FeatureContext,
    FeatureStorage,
    LoadedFeature,
    PlayerRow,
    log_fields,
)

logger = logging.getLogger(__name__)


def validate(feature: LoadedFeature[CardsSettings]) -> None:
    """The enabled collections are valid, and settings and triggers refer to what they have."""
    assembled = assemble_feature(feature)
    for warning in assembled.warnings:
        logger.warning("%s", warning)
    # Not a warning: a pack may be meant for the admin area only.
    if left := packs_without_trigger(assembled.collections, feature.triggers(OPEN_PACK)):
        logger.info(
            "No reward or command opens these packs: %s. Set rewards on the %s page, tab Rewards",
            ", ".join(left),
            feature.settings.catalog_title,
        )


def _is_ready(assembled: Assembled) -> bool:
    """There are cards to play with and a pack to win them."""
    return assembled.game is not None and len(assembled.game.packs) > 0


def _guided_setup(ctx: FeatureContext[CardsSettings], assembled: Assembled) -> None:
    ctx.guided_setup(title=ctx.settings.setup_title, module="setup.js", ready=_is_ready(assembled))


def _collections(
    ctx: FeatureContext[CardsSettings],
    library: CollectionLibrary,
    assembled: Assembled,
    storage: FeatureStorage,
) -> APIRouter:
    return collections_router(
        library,
        ctx.settings,
        ctx.feature.triggers(OPEN_PACK),
        assembled.collections,
        storage,
        ctx,
        set_up=assembled.game is not None,
        ready=_is_ready(assembled),
    )


def _set_up_without_cards(
    ctx: FeatureContext[CardsSettings], library: CollectionLibrary, assembled: Assembled
) -> None:
    """Nobody can play yet: only the Card catalog page works, everything else says so."""
    texts = ctx.settings.texts
    router = APIRouter()

    @router.get("/player")
    async def player(_: CurrentViewer) -> None:  # pyright: ignore[reportUnusedFunction]
        raise HTTPException(503, texts.not_set_up)

    ctx.web(title=ctx.settings.page_title, router=router, pages="pages")
    ctx.admin(
        title=ctx.settings.admin_title,
        router=_collections(ctx, library, assembled, ctx.open_storage(store.MIGRATIONS)),
        pages={ctx.settings.catalog_title: "catalog.js"},
    )
    _guided_setup(ctx, assembled)

    async def refuse(event: ActionTriggered) -> None:
        if event.redemption_id is not None:
            await ctx.publish(
                CompleteRedemption(redemption_id=event.redemption_id, outcome="canceled")
            )
        if event.chat_message_id is not None:
            await ctx.publish(
                SendChatMessage(text=texts.not_set_up, reply_to_message_id=event.chat_message_id)
            )

    for name in ctx.feature.config.actions:
        ctx.action(name, refuse)
    for name in (OPEN, JOIN):  # only offered while a boss fight is possible
        ctx.switch_action(name, on=False)


def setup(ctx: FeatureContext[CardsSettings]) -> None:
    library = CollectionLibrary(ctx.feature.files_dir)
    assembled = assemble_feature(ctx.feature)
    if assembled.game is None:
        _set_up_without_cards(ctx, library, assembled)
        return
    settings = assembled.game
    storage = ctx.open_storage(
        store.MIGRATIONS, prepare=partial(store.adopt_ids, card_ids=list(settings.card_by_id))
    )
    ctx.web(title=settings.page_title, router=player_router(settings, storage), pages="pages")
    rng = random.Random()

    async def find_players(query: str) -> list[PlayerRow]:
        return [
            PlayerRow(found.player, {"owned": found.owned, "won": found.wins, "lost": found.losses})
            for found in await storage.run(partial(store.find_players, query=query))
        ]

    def duel_cue(
        result: CombatResult,
        fighters: Sequence[Combatant],
        replay: ReplaySettings = settings.duels.replay,
    ) -> tuple[dict[str, JsonValue], int]:
        return replay_data(
            result,
            fighters,
            replay=replay,
            image_of=settings.image_of,
            color_of=lambda card: settings.rarities[card.rarity].color,
        )

    duels = setup_duels(
        ctx,
        settings,
        settings.combat,
        settings.duels,
        duel_cue,
        storage,
        auto_equip=settings.auto_equip,
    )

    boss_fights = setup_boss_fights(ctx, storage, settings, duels)

    async def preview_pack(*, viewer: str, pack: Pack, cards: Sequence[Card]) -> None:
        pages = -(-len(cards) // settings.reveal.cards_per_page)
        await ctx.play_cue(
            "pack_opened",
            duration_ms=pages * settings.reveal.page_ms,
            **reveal_data(settings, viewer, pack, cards),
        )

    async def preview_duel(
        *, result: CombatResult, fighters: Sequence[Combatant], replay: ReplaySettings
    ) -> None:
        cue, duration_ms = duel_cue(result, fighters, replay)
        await duels.replays.add_preview(cue=cue, duration_ms=duration_ms)

    router = admin_router(
        settings,
        storage,
        rng,
        preview_pack=preview_pack,
        preview_duel=preview_duel,
        access=ctx,
        boss_fights=boss_fights,
    )
    router.include_router(_collections(ctx, library, assembled, storage))
    labels = settings.admin_labels
    ctx.admin(
        title=settings.admin_title,
        router=router,
        tabs={
            labels.overview_tab: "player/overview.js",
            labels.inventory_tab: "player/inventory.js",
            labels.characters_tab: "player/characters.js",
            labels.duels_tab: "player/duels.js",
            labels.boss_fights_tab: "player/boss_fights.js",
        },
        find_players=find_players,
        columns={
            "owned": labels.owned_column,
            "won": labels.wins_column,
            "lost": labels.losses_column,
        },
        pages={
            settings.boss_fight_title: "boss_fight.js",
            settings.catalog_title: "catalog.js",
        },
        tools={
            settings.balancing_title: "balance.js",
            settings.simulators_title: "simulators.js",
        },
    )
    _guided_setup(ctx, assembled)

    async def complete(event: ActionTriggered, outcome: Literal["fulfilled", "canceled"]) -> None:
        if event.redemption_id is not None:
            await ctx.publish(
                CompleteRedemption(redemption_id=event.redemption_id, outcome=outcome)
            )

    async def open_pack(event: ActionTriggered) -> None:
        pack = settings.pack_by_id.get(event.args.get("pack", ""))
        if pack is None:  # the trigger's collection is missing or disabled
            logger.warning("Refused to open pack %r: it doesn't exist", event.args.get("pack"))
            await complete(event, "canceled")
            return
        cards = roll_pack(pack, settings.cards, rng)
        # If storing fails, the handler raises and the game host refunds the redemption.
        equipped = await storage.run(
            partial(
                store.receive_cards,
                catalog=settings,
                viewer=event.viewer,
                cards=cards,
                equip=settings.auto_equip,
            )
        )
        logger.info(
            "Opened %s: %s",
            pack.id,
            ", ".join(card.id for card in cards),
            extra=log_fields(pack=pack.id, equipped=len(equipped)),
        )
        pages = -(-len(cards) // settings.reveal.cards_per_page)  # rounded up
        await ctx.play_cue(
            "pack_opened",
            duration_ms=pages * settings.reveal.page_ms,
            **reveal_data(settings, event.viewer.display_name, pack, cards),
        )
        await complete(event, "fulfilled")

    async def show_inventory(event: ActionTriggered) -> None:
        # The player page shows the whole inventory and loadout; the command just shares the link.
        def touch(db: sqlite3.Connection) -> None:
            store.ensure_player(db, settings, event.viewer, equip=settings.auto_equip)

        await storage.run(touch)
        url = settings.player_page_url if settings.player_page_url is not None else ctx.page_url()
        if url is None:
            logger.warning(
                "No player page URL available (web page disabled and player_page_url not set)"
            )
            text = format_player_page_unavailable(settings.texts, event.viewer.display_name)
        else:
            text = format_player_page(settings.texts, event.viewer.display_name, url)
        await ctx.publish(SendChatMessage(text=text, reply_to_message_id=event.chat_message_id))

    async def show_loadout(event: ActionTriggered) -> None:
        def load(db: sqlite3.Connection) -> tuple[dict[str, int], str, dict[str, list[str]]]:
            store.ensure_player(db, settings, event.viewer, equip=settings.auto_equip)
            return store.player_view(db, settings, event.viewer.id)

        _, character_id, loadout = await storage.run(load)
        text = format_loadout(
            settings,
            settings.texts,
            event.viewer.display_name,
            settings.character_by_id[character_id],
            loadout,
        )
        await ctx.publish(SendChatMessage(text=text, reply_to_message_id=event.chat_message_id))

    ctx.action(OPEN_PACK, open_pack)
    ctx.action("show_inventory", show_inventory)
    ctx.action("show_loadout", show_loadout)
