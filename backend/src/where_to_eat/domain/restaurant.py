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
ABANDONED_AFTER = timedelta(hours=6)  # a check that is still not over: its process has died
READ_OLD_AGAIN_AFTER = timedelta(days=7)  # not at once: a menu that can't be read again stays old
GONE_AFTER = timedelta(days=1)  # without a domain. We could be without internet ourselves, so once is not enough


class InvalidRestaurant(Exception):
    pass


class TooManyDeleted(Exception):
    pass


class Problem(Enum):
    NO_DOMAIN = auto()
    BLOCKED = auto()
    DOWN = auto()


class Reason(Enum):
    NO_MENU = "no_menu"
    BLOCKED = "blocked"
    UNREACHABLE = "unreachable"
    WEBSITE_GONE = "website_gone"  # no domain any more. The restaurant itself can still be open
    ERROR = "error"  # ours, or the AI's


RETRY_AFTER = {Reason.ERROR: timedelta(days=1), Reason.UNREACHABLE: timedelta(days=7)}


@dataclass(frozen=True, slots=True)
class New:
    """Its website was never checked."""


@dataclass(frozen=True, slots=True)
class Checking:
    started_at: datetime
    no_domain_since: datetime | None = None  # what the check before has seen


@dataclass(frozen=True, slots=True)
class Ready:
    checked_at: datetime
    finder_version: int = FINDER_VERSION


@dataclass(frozen=True, slots=True)
class Failed:
    checked_at: datetime
    reason: Reason
    finder_version: int = FINDER_VERSION
    no_domain_since: datetime | None = None


@dataclass(frozen=True, slots=True)
class Deleted:
    """No source lists it any more."""


type Status = New | Checking | Ready | Failed | Deleted


def start_check(before: Status, now: datetime) -> Checking:
    return Checking(now, before.no_domain_since if isinstance(before, Checking | Failed) else None)


def after_import(status: Status, *, is_listed: bool) -> Status:
    if not is_listed:
        return Deleted()
    return New() if isinstance(status, Deleted) else status


def refuse_mass_deletion(before: Set[UUID], after: Set[UUID]) -> None:
    if len(gone := before - after) > len(before) / 2:
        raise TooManyDeleted(f"{len(gone)} of {len(before)} restaurants are gone: the source must be incomplete")


@dataclass(frozen=True, slots=True, kw_only=True)
class Restaurant:
    id: UUID
    name: str
    city: City
    location: Coordinates
    address: Address | None = None
    website: str | None = None
    status: Status = New()
    menus: tuple[Menu, ...] = ()
    pages_without_menu: frozenset[str] = frozenset()  # their hashes: the AI is not paid again for them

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

    @property
    def _check(self) -> Checking:
        if not isinstance(self.status, Checking):
            raise InvalidRestaurant(f"{self.name} is not being checked")
        return self.status

    def finish_check(
        self, menus: Iterable[Menu], pages_without_menu: Iterable[str], problems: Set[Problem]
    ) -> Restaurant:
        """No menus: we could not read any, so the old ones stay."""
        found = tuple(menus)
        is_ready = found or (self.menus and not problems)
        return replace(
            self,
            menus=found or self.menus,
            pages_without_menu=frozenset(pages_without_menu),
            status=Ready(self._check.started_at) if is_ready else _without_menu(self._check, problems),
        )

    def fail_check(self, pages_without_menu: Iterable[str]) -> Restaurant:
        status = Failed(self._check.started_at, Reason.ERROR)
        return replace(self, status=status, pages_without_menu=frozenset(pages_without_menu))

    def change_website(self, website: str | None) -> Restaurant:
        """Its menus stay until the new website is read."""
        return replace(self, website=website, status=New())

    def correct_website(self, website: str | None) -> Restaurant:
        """The old one was of another restaurant, and so are its menus."""
        return replace(self.change_website(website), menus=())

    def with_name_from(self, menu_names: Iterable[str]) -> Restaurant:
        """Sources call some places just "Restaurant": take the name on a menu, if it says more."""
        better = next((name for name in menu_names if not is_generic(name)), None)
        return replace(self, name=better) if better and is_generic(self.name) else self


def _without_menu(check: Checking, problems: Set[Problem]) -> Failed:
    now = check.started_at
    if Problem.NO_DOMAIN in problems:
        since = check.no_domain_since or now
        reason = Reason.WEBSITE_GONE if now - since >= GONE_AFTER else Reason.UNREACHABLE
        return Failed(now, reason, no_domain_since=since)
    if Problem.BLOCKED in problems:
        return Failed(now, Reason.BLOCKED)
    return Failed(now, Reason.UNREACHABLE if Problem.DOWN in problems else Reason.NO_MENU)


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
        match self.status:
            case New() | Deleted():
                return datetime.min.replace(tzinfo=UTC)
            case Checking(since) | Ready(since) | Failed(since):
                return since

    def is_due(self, now: datetime) -> bool:
        worth_reading = self.website is not None and self.kinds is not None and is_worth_reading(self.name, self.kinds)
        if not self.dish_count and not worth_reading:
            return False
        match self.status:
            case Deleted():
                return False
            case New():
                return True
            case Checking(started_at):
                return now - started_at >= ABANDONED_AFTER
            case Ready(checked_at, finder_version):
                better_way = finder_version < FINDER_VERSION and self.dish_count < FEW_DISHES
                wait = READ_OLD_AGAIN_AFTER if self.has_old_reading else CHECK_AGAIN_AFTER
                return better_way or now - checked_at >= wait
            case Failed(checked_at, reason, finder_version):
                wait = RETRY_AFTER.get(reason, CHECK_AGAIN_AFTER)
                return finder_version < FINDER_VERSION or now - checked_at >= wait
