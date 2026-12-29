from collections.abc import Iterable, Set
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import Enum, auto
from urllib.parse import urlsplit
from uuid import UUID

from where_to_eat.domain.geography import Address, City, Coordinates
from where_to_eat.domain.listing import is_worth_reading
from where_to_eat.domain.menu import FEW_DISHES, Menu
from where_to_eat.domain.names import is_generic

FINDER_VERSION = 2  # raise it after changing how we find menus: places with no menu or a tiny one are checked again
CHECK_AGAIN_AFTER = timedelta(days=90)
GONE_AFTER = timedelta(days=1)  # without a domain. We could be without internet ourselves, so once is not enough


class InvalidRestaurant(Exception):
    pass


class Problem(Enum):
    NO_DOMAIN = auto()
    BLOCKED = auto()
    DOWN = auto()


@dataclass(frozen=True, slots=True)
class NeverChecked:
    pass


@dataclass(frozen=True, slots=True)
class CheckFailed:
    """Our own error, or the AI's."""

    checked_at: datetime


@dataclass(frozen=True, slots=True)
class Ready:
    checked_at: datetime
    finder_version: int = FINDER_VERSION


@dataclass(frozen=True, slots=True)
class NoMenu:
    checked_at: datetime
    finder_version: int = FINDER_VERSION


@dataclass(frozen=True, slots=True)
class Blocked:
    checked_at: datetime
    finder_version: int = FINDER_VERSION


@dataclass(frozen=True, slots=True)
class Unreachable:
    checked_at: datetime
    finder_version: int = FINDER_VERSION
    no_domain_since: datetime | None = None


@dataclass(frozen=True, slots=True)
class WebsiteGone:
    """The domain does not exist any more. The restaurant itself can still be open."""

    checked_at: datetime
    no_domain_since: datetime
    finder_version: int = FINDER_VERSION


type Status = NeverChecked | CheckFailed | Ready | NoMenu | Blocked | Unreachable | WebsiteGone


@dataclass(frozen=True, slots=True, kw_only=True)
class Restaurant:
    id: UUID
    name: str
    city: City
    location: Coordinates
    address: Address | None = None
    website: str | None = None
    status: Status = NeverChecked()
    menus: tuple[Menu, ...] = ()
    pages_without_menu: frozenset[str] = frozenset()  # their hashes: the AI is not paid again for them
    revision: int = 1  # counts the saves, so a late save does not overwrite a newer one

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise InvalidRestaurant("a restaurant needs a name")
        if self.website is not None and not self.website.startswith(("https://", "http://")):
            raise InvalidRestaurant(f"{self.name}: website {self.website!r}")
        if isinstance(self.status, Ready) and not self.menus:
            raise InvalidRestaurant(f"{self.name} is ready without a menu")

    @property
    def dish_count(self) -> int:
        return sum(len(menu.dishes) for menu in self.menus)

    @property
    def website_host(self) -> str | None:
        """Branches of a chain share it, and its menus."""
        try:
            host = urlsplit(self.website or "").hostname
        except ValueError:
            return None
        return host.removeprefix("www.") if host else None

    def finish_check(
        self, now: datetime, menus: Iterable[Menu], pages_without_menu: Iterable[str], problems: Set[Problem]
    ) -> Restaurant:
        """`now` is when the check started. No menus: we could not read any, so the old ones stay."""
        menus = tuple(menus) or self.menus
        return replace(
            self,
            menus=menus,
            pages_without_menu=frozenset(pages_without_menu),
            status=Ready(now) if menus else _without_menu(self.status, problems, now),
        )

    def fail_check(self, now: datetime, pages_without_menu: Iterable[str]) -> Restaurant:
        return replace(self, status=CheckFailed(now), pages_without_menu=frozenset(pages_without_menu))

    def change_website(self, website: str | None) -> Restaurant:
        """Its menus stay until the new website is read."""
        return replace(self, website=website, status=self.status if isinstance(self.status, Ready) else NeverChecked())

    def correct_website(self, website: str | None) -> Restaurant:
        """The old one was of another restaurant, and so are its menus."""
        return replace(self.change_website(website), status=NeverChecked(), menus=())

    def with_name_from(self, menu_names: Iterable[str]) -> Restaurant:
        """Sources call some places just "Restaurant": take the name on a menu, if it says more."""
        better = next((name for name in menu_names if not is_generic(name)), None)
        return replace(self, name=better) if better and is_generic(self.name) else self


def _without_menu(before: Status, problems: Set[Problem], now: datetime) -> Status:
    if Problem.NO_DOMAIN in problems:
        since = (before.no_domain_since if isinstance(before, Unreachable | WebsiteGone) else None) or now
        return WebsiteGone(now, since) if now - since >= GONE_AFTER else Unreachable(now, no_domain_since=since)
    if Problem.BLOCKED in problems:
        return Blocked(now)
    if Problem.DOWN in problems:
        return Unreachable(now)
    return NoMenu(now)


@dataclass(frozen=True, slots=True)
class Summary:
    """What decides if a restaurant must be checked, without loading its menus."""

    id: UUID
    name: str
    website: str | None
    status: Status
    kinds: tuple[str, ...] | None  # None: no source says it
    dish_count: int
    has_old_reading: bool

    @property
    def waiting_since(self) -> datetime:
        return datetime.min.replace(tzinfo=UTC) if isinstance(self.status, NeverChecked) else self.status.checked_at

    def is_due(self, now: datetime) -> bool:
        worth_reading = self.website is not None and self.kinds is not None and is_worth_reading(self.name, self.kinds)
        if not self.dish_count and not worth_reading:
            return False
        match self.status:
            case NeverChecked() | CheckFailed() | Unreachable():
                return True
            case Ready(checked_at, finder_version):
                better_way = finder_version < FINDER_VERSION and self.dish_count < FEW_DISHES
                return better_way or self.has_old_reading or now - checked_at >= CHECK_AGAIN_AFTER
            case NoMenu(checked_at, version) | Blocked(checked_at, version) | WebsiteGone(checked_at, _, version):
                return version < FINDER_VERSION or now - checked_at >= CHECK_AGAIN_AFTER
