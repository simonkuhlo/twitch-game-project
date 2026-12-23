"""The feature's settings and action handlers: the Twitch-facing side of the card game."""

import logging
import random
import sqlite3
from collections.abc import Sequence
from functools import partial
from itertools import batched
from typing import Literal, cast

from fastapi import APIRouter, HTTPException
from pydantic import Field, JsonValue, model_validator

from tg_contracts import ActionTriggered, CompleteRedemption, SendChatMessage, Viewer
from tg_feature_cards import store
from tg_feature_cards.admin_api import admin_router
from tg_feature_cards.chat import (
    ChatTexts,
    format_loadout,
    format_player_page,
    format_player_page_unavailable,
)
from tg_feature_cards.collections_api import collections_router
from tg_feature_cards.domain import (
    Card,
    CardKind,
    Catalog,
    Character,
    Pack,
    Rarity,
    StrictModel,
    WeaponCard,
    is_equipable,
    roll_pack,
)
from tg_feature_cards.domain.combat import Combatant, CombatResult, CombatRules
from tg_feature_cards.duels import DuelSettings, setup_duels
from tg_feature_cards.library import Assembled, CollectionLibrary, assemble_feature
from tg_feature_cards.player_api import player_router
from tg_feature_cards.replay import ReplaySettings, replay_data
from tg_feature_cards.rewards import OPEN_PACK, NewReward, packs_without_trigger
from tg_feature_cards.sharing import CollectionLimits
from tg_runtime import CurrentViewer, FeatureContext, FeatureStorage, LoadedFeature, log_fields

logger = logging.getLogger(__name__)


class RevealSettings(StrictModel):
    """How the overlay shows an opened pack: all cards at once in a grid, in pages if needed."""

    cards_per_page: int = Field(default=6, ge=1)
    """Cards shown at once. A pack with more cards shows them in several pages, one by one."""
    page_ms: int = Field(default=6000, ge=500)
    """How long each page is shown, in milliseconds."""
    card_variant: Literal["compact", "detailed"] = "compact"
    """Card face the reveal draws: ``compact`` (image, name, one line; reads well on stream)
    or ``detailed`` (header, image, info bar, stats). Template ``cues/card-<variant>.html``."""


class DefaultImages(StrictModel):
    """Overlay images (relative to the assets folder) for cards and packs without their own."""

    weapon: str = "images/weapon.svg"
    trait: str = "images/trait.svg"
    burn_trait: str = "images/burn_trait.svg"
    pack: str = "images/pack.svg"
    character: str = "images/character.svg"
    """For character cards without their own ``image`` (also in the duel replay)."""

    def of(self, kind: CardKind) -> str:
        match kind:
            case "weapon":
                return self.weapon
            case "trait":
                return self.trait
            case "burn_trait":
                return self.burn_trait
            case "character":
                return self.character


class BalancingSettings(StrictModel):
    """The admin area's *Balancing* page."""

    default_runs: int = Field(default=200, ge=1)
    """Duels per pair the page suggests."""
    max_duels: int = Field(default=50_000, ge=1)
    """Most duels one run of the page may simulate (pairs times runs); about 4000 per second."""


class SimulatorSettings(StrictModel):
    """The admin area's *Simulators* page."""

    max_per_side: int = Field(default=5, ge=1)
    """Most fighters on one side of a test duel. The more there are, the smaller the overlay
    shows them."""


class NewCollection(StrictModel):
    """What a collection created on the *Card catalog* page starts with."""

    rarities: dict[str, Rarity] = Field(default_factory=dict[str, Rarity])
    """From most common to rarest."""
    weapon_types: tuple[str, ...] = ()
    action_types: tuple[str, ...] = ()


class CardsRules(StrictModel):
    """The settings the running game uses as they are."""

    auto_equip: bool = True
    """Put newly pulled equipable cards into free matching slots of the player's active
    character."""
    combat: CombatRules = CombatRules()
    duels: DuelSettings = DuelSettings()
    reveal: RevealSettings = RevealSettings()
    images: DefaultImages = DefaultImages()
    texts: ChatTexts = ChatTexts()
    player_page_url: str | None = None
    """Link the ``show_collection`` command posts in chat (the player page's cards view).
    When not set, the address is taken from the running web server (``config/web.toml``)."""
    page_title: str = Field(default="Your cards", min_length=1)
    """Name of this feature's part of the player page, in its navigation."""
    admin_title: str = Field(default="Cards", min_length=1)
    """Heading of this feature's panel on a player in the admin area."""
    balancing_title: str = Field(default="Balancing", min_length=1)
    """Name of the admin area's balancing page."""
    catalog_title: str = Field(default="Card catalog", min_length=1)
    """Name of the admin area's card catalog editor."""
    simulators_title: str = Field(default="Simulators", min_length=1)
    """Name of the admin area's overlay simulator page."""
    balancing: BalancingSettings = BalancingSettings()
    simulators: SimulatorSettings = SimulatorSettings()

    def image_of(self, card: Card) -> str:
        return card.image or self.images.of(card.kind)


_MOVED = ("rarities", "weapon_types", "action_types", "cards", "packs")


class CardsSettings(CardsRules):
    """``[settings]`` of ``config/features/cards.toml``."""

    collections: tuple[str, ...] = ()
    """Ids of the enabled collections (folders in ``data/cards/collections/``). If two define
    the same rarity, the first one's name and color count."""
    default_character: str | None = None
    """Id of the character card every player can play, owned or not (``western/hero``). New
    players start with it. Omitted: the first character of the enabled collections."""
    starter_cards: dict[str, int] = Field(default_factory=dict)
    """Card ids new players receive once (card id -> number of copies). Character cards
    included."""
    new_collection: NewCollection = NewCollection()
    new_reward: NewReward = NewReward()
    collection_limits: CollectionLimits = CollectionLimits()

    @model_validator(mode="before")
    @classmethod
    def _content_is_in_collections(cls, data: object) -> object:
        if isinstance(data, dict) and (moved := [key for key in _MOVED if key in data]):
            raise ValueError(
                f"{', '.join(moved)}: cards and packs belong into a collection now, see "
                "'Moving an old card list' in features/cards/README.md"
            )
        return cast(object, data)


class CardsGame(CardsRules, Catalog):
    """What the running game works with: the rules and the catalog of all enabled
    collections. Made by :func:`~tg_feature_cards.library.assemble`."""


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


def reveal_data(
    settings: CardsGame, viewer: str, pack: Pack, cards: Sequence[Card]
) -> dict[str, JsonValue]:
    """The ``pack_opened`` cue's data. Its pages are shown one after another."""
    shown: list[JsonValue] = [
        {
            "name": card.name,
            "kind": card.kind,
            "kind_name": settings.texts.kinds.of(card.kind),
            "rarity": settings.rarities[card.rarity].name,
            "color": settings.rarities[card.rarity].color,
            "image": settings.image_of(card),
            "description": card.description,
            "passive": (
                {"name": card.passive.name, "description": card.passive.description}
                if isinstance(card, WeaponCard | Character) and card.passive
                else None
            ),
            "size": card.size if is_equipable(card) else None,
            "weapon": (
                {
                    "weapon_type": card.weapon_type,
                    "action_type": card.action_type,
                    "damage": card.damage,
                    "accuracy": card.accuracy,
                    "cycle_time": card.cycle_time,
                    "reload_time": card.reload_time,
                    "max_loaded_ammo": card.max_loaded_ammo,
                    "crit_multiplier": card.crit_multiplier,
                }
                if isinstance(card, WeaponCard)
                else None
            ),
            "character": (
                {
                    "stats": card.stats.model_dump(),
                    "slots": [{"name": g.name, "amount": g.amount} for g in card.slots],
                }
                if isinstance(card, Character)
                else None
            ),
        }
        for card in cards
    ]
    pages: list[JsonValue] = [
        {"cards": list(page)}
        for page in batched(shown, settings.reveal.cards_per_page, strict=False)
    ]
    return {
        "viewer": viewer,
        "pack": pack.name,
        "pack_image": pack.image or settings.images.pack,
        "count": len(cards),
        "page_ms": settings.reveal.page_ms,
        "page_count": len(pages),
        "variant": settings.reveal.card_variant,
        "pages": pages,
    }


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
        tools={ctx.settings.catalog_title: "catalog.js"},
    )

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

    async def find_players(query: str, limit: int) -> list[Viewer]:
        return await storage.run(partial(store.find_players, query=query, limit=limit))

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

    enqueue_duel = setup_duels(
        ctx,
        settings,
        settings.combat,
        settings.duels,
        duel_cue,
        storage,
        auto_equip=settings.auto_equip,
    )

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
        await enqueue_duel(cue=cue, duration_ms=duration_ms)

    router = admin_router(
        settings,
        storage,
        rng,
        preview_pack=preview_pack,
        preview_duel=preview_duel,
        access=ctx,
    )
    router.include_router(_collections(ctx, library, assembled, storage))
    ctx.admin(
        title=settings.admin_title,
        router=router,
        panel="admin.js",
        find_players=find_players,
        tools={
            settings.catalog_title: "catalog.js",
            settings.balancing_title: "balance.js",
            settings.simulators_title: "simulators.js",
        },
    )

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

    async def show_collection(event: ActionTriggered) -> None:
        # The player page shows the full collection and loadout; the command just shares the link.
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
    ctx.action("show_collection", show_collection)
    ctx.action("show_loadout", show_loadout)
