"""The feature's settings, and what the running game makes of them.

Settings of one topic are defined where they are used (duels, boss fights, chat texts, rewards,
imports); here they come together.
"""

from typing import Literal, cast

from pydantic import Field, model_validator

from tg_feature_cards.bosses.settings import BossFightSettings
from tg_feature_cards.chat import ChatTexts
from tg_feature_cards.collections.rewards import NewReward
from tg_feature_cards.collections.sharing import CollectionLimits
from tg_feature_cards.combat_overlay.sprites import SpriteSettings
from tg_feature_cards.domain import Card, CardKind, Catalog, Rarity, StrictModel
from tg_feature_cards.domain.combat import CombatRules
from tg_feature_cards.duels.settings import DuelSettings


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
    action: str = "images/action.svg"
    passive: str = "images/passive.svg"
    consumable: str = "images/consumable.svg"
    pack: str = "images/pack.svg"
    character: str = "images/character.svg"
    """For character cards without their own ``image`` (also in the duel replay)."""
    boss: str = "images/boss.svg"
    """For boss cards without their own ``image`` (also in the boss fight)."""

    def of(self, kind: CardKind) -> str:
        match kind:
            case "weapon":
                return self.weapon
            case "action":
                return self.action
            case "passive":
                return self.passive
            case "consumable":
                return self.consumable
            case "character":
                return self.character
            case "boss":
                return self.boss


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


class AdminLabels(StrictModel):
    """What the admin area calls the tabs of a player and the columns of the player list."""

    overview_tab: str = Field(default="Overview", min_length=1)
    inventory_tab: str = Field(default="Inventory", min_length=1)
    characters_tab: str = Field(default="Characters", min_length=1)
    duels_tab: str = Field(default="Duels", min_length=1)
    boss_fights_tab: str = Field(default="Boss fights", min_length=1)
    owned_column: str = Field(default="Cards", min_length=1)
    """How many cards a player owns, every copy counted."""
    wins_column: str = Field(default="Won", min_length=1)
    losses_column: str = Field(default="Lost", min_length=1)


class NewCollection(StrictModel):
    """What a collection created on the *Card catalog* page starts with."""

    rarities: dict[str, Rarity] = Field(default_factory=dict[str, Rarity])
    """From most common to rarest."""
    weapon_types: tuple[str, ...] = ()
    fire_modes: tuple[str, ...] = ()


class CardsRules(StrictModel):
    """The settings the running game uses as they are."""

    auto_equip: bool = True
    """Put newly pulled equipable cards into free matching slots of the player's active
    character."""
    combat: CombatRules = CombatRules()
    duels: DuelSettings = DuelSettings()
    boss_fight: BossFightSettings = BossFightSettings()
    reveal: RevealSettings = RevealSettings()
    images: DefaultImages = DefaultImages()
    sprites: SpriteSettings = SpriteSettings()
    texts: ChatTexts = ChatTexts()
    player_page_url: str | None = None
    """Link the ``show_inventory`` command posts in chat (the player page's cards view).
    When not set, the address is taken from the running web server (``config/web.toml``)."""
    page_title: str = Field(default="Trading card game", min_length=1)
    """Name of this feature's part of the player page, in its navigation."""
    admin_title: str = Field(default="Cards", min_length=1)
    """Names this feature in the admin area where several features have tabs for a player."""
    admin_labels: AdminLabels = AdminLabels()
    balancing_title: str = Field(default="Balancing", min_length=1)
    """Name of the admin area's balancing page."""
    catalog_title: str = Field(default="Card catalog", min_length=1)
    """Name of the admin area's card catalog editor."""
    boss_fight_title: str = Field(default="Boss fight", min_length=1)
    """Name of the admin area's page that controls the boss fight."""
    simulators_title: str = Field(default="Simulators", min_length=1)
    """Name of the admin area's overlay simulator page."""
    setup_title: str = Field(default="Trading card game", min_length=1)
    """What the guided setup is for: the manager and the admin area show "Setup: " and this."""
    balancing: BalancingSettings = BalancingSettings()
    simulators: SimulatorSettings = SimulatorSettings()

    def image_of(self, card: Card) -> str:
        return card.image or self.images.of(card.kind)


def image_url(settings: CardsRules, card: Card) -> str:
    """Where the player page gets the card's image."""
    return f"/f/cards/assets/{settings.image_of(card)}"


_MOVED = ("rarities", "weapon_types", "fire_modes", "cards", "packs")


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
                "features/cards/docs/collections.md#moving-an-old-card-list"
            )
        return cast(object, data)


class CardsGame(CardsRules, Catalog):
    """What the running game works with: the rules and the catalog of all enabled
    collections. Made by :func:`~tg_feature_cards.collections.library.assemble`."""
