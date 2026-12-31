from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import Enum
from urllib.parse import urlsplit
from uuid import UUID

from where_to_eat.domain.geography import Address, City, Coordinates
from where_to_eat.domain.menu import FEW_DISHES, Menu
from where_to_eat.domain.names import is_generic

FINDER_VERSION = 3  # raise it after changing how we find menus: failed checks and tiny menus are checked again
CHECK_AGAIN_AFTER = timedelta(days=90)
ABANDONED_AFTER = timedelta(hours=6)  # a check that is still not over: its process has died
READ_OLD_AGAIN_AFTER = timedelta(days=7)  # not at once: a menu that can't be read again stays old
SPREAD_OLD_OVER = 30  # days. Each restaurant has its own one, so a bad READER_VERSION is noticed before all is paid


class InvalidRestaurant(Exception):
    pass


class TooManyDeleted(Exception):
    pass


class Reason(Enum):
    """Of several problems in one check, the first in this order is the reason."""

    NO_DOMAIN = "no_domain"  # the restaurant itself can still be open
    UNREACHABLE = "unreachable"
    BLOCKED = "blocked"
    PAGE_MISSING = "page_missing"
    NO_MENU = "no_menu"
    ERROR = "error"  # ours, or the AI's


DOWN = (Reason.NO_DOMAIN, Reason.UNREACHABLE)


@dataclass(frozen=True, slots=True)
class Running:
    started_at: datetime
    times_down: int = 0  # in a row, before this check
    times_failed: int = 0


@dataclass(frozen=True, slots=True)
class Found:
    started_at: datetime
    finder_version: int = FINDER_VERSION


@dataclass(frozen=True, slots=True)
class Failed:
    started_at: datetime
    reason: Reason
    times_down: int = 0  # in a row, with this check
    finder_version: int = FINDER_VERSION
    error: str | None = None
    times_failed: int = 0  # the same for our errors and the AI's

    def __post_init__(self) -> None:
        if (self.reason in DOWN) != (self.times_down > 0):
            raise InvalidRestaurant(f"{self.reason}, but {self.times_down} times down")
        if self.reason is not Reason.ERROR and self.times_failed:
            raise InvalidRestaurant(f"{self.reason}, but {self.times_failed} times failed")

    @property
    def retry_after(self) -> timedelta:
        if self.reason is Reason.ERROR:
            return _doubled(1, self.times_failed)
        if self.reason in DOWN:
            return _doubled(7, self.times_down)
        return CHECK_AGAIN_AFTER


def _doubled(days: int, times: int) -> timedelta:
    return timedelta(days=min(days * 2 ** max(times - 1, 0), CHECK_AGAIN_AFTER.days))


type Check = Running | Found | Failed


class State(Enum):
    ACTIVE = "active"
    DELETED = "deleted"  # no source lists it any more. It can come back


def state_after_import(*, is_listed: bool) -> State:
    return State.ACTIVE if is_listed else State.DELETED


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
    last_check: Check | None = None  # of its present website
    menus: tuple[Menu, ...] = ()
    pages_without_menu: frozenset[str] = frozenset()  # their hashes: the AI is not paid again for them
    version: int = 1

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise InvalidRestaurant("a restaurant needs a name")
        if self.website is not None and not self.website.startswith(("https://", "http://")):
            raise InvalidRestaurant(f"{self.name}: website {self.website!r}")
        if isinstance(self.last_check, Found) and not self.menus:
            raise InvalidRestaurant(f"{self.name}: a menu was found, but there is none")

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

    def start_check(self, now: datetime) -> Restaurant:
        before = self.last_check
        running = Running(now)
        if isinstance(before, Running | Failed):
            running = Running(now, before.times_down, before.times_failed)
        return replace(self, last_check=running)

    @property
    def _running(self) -> Running:
        if not isinstance(self.last_check, Running):
            raise InvalidRestaurant(f"{self.name} is not being checked")
        return self.last_check

    def finish_check(
        self, menus: Iterable[Menu], pages_without_menu: Iterable[str], problems: Mapping[Reason, str]
    ) -> Restaurant:
        """No menus: we could not read any, so the old ones stay."""
        found = tuple(menus)
        return replace(
            self,
            menus=found or self.menus,
            pages_without_menu=frozenset(pages_without_menu),
            last_check=Found(self._running.started_at) if found else _without_menu(self._running, problems),
        )

    def fail_check(self, pages_without_menu: Iterable[str], error: str, *, is_ai_limit: bool = False) -> Restaurant:
        """The AI limit says nothing about this restaurant: it is tried after a day, and the count starts again."""
        times_failed = 0 if is_ai_limit else self._running.times_failed + 1
        failed = Failed(self._running.started_at, Reason.ERROR, error=error, times_failed=times_failed)
        return replace(self, last_check=failed, pages_without_menu=frozenset(pages_without_menu))

    def change_website(self, website: str | None) -> Restaurant:
        """Its menus stay until the new website is read."""
        return replace(self, website=website, last_check=None)

    def correct_website(self, website: str | None) -> Restaurant:
        """The old one was of another restaurant, and so are its menus."""
        return replace(self.change_website(website), menus=())

    def with_name_from(self, menu_names: Iterable[str]) -> Restaurant:
        """Sources call some places just "Restaurant": take the name on a menu, if it says more."""
        better = next((name for name in menu_names if not is_generic(name)), None)
        return replace(self, name=better) if better and is_generic(self.name) else self


def _without_menu(check: Running, problems: Mapping[Reason, str]) -> Failed:
    reason = next((reason for reason in Reason if reason in problems), Reason.NO_MENU)
    times_down = check.times_down + 1 if reason in DOWN else 0
    return Failed(check.started_at, reason, times_down, error=problems.get(reason))


@dataclass(frozen=True, slots=True)
class Summary:
    """What decides if a restaurant must be checked, without loading its menus."""

    id: UUID
    name: str
    website: str | None
    state: State
    last_check: Check | None
    version: int
    dish_count: int
    has_old_reading: bool

    @property
    def waiting_since(self) -> datetime:
        return self.last_check.started_at if self.last_check else datetime.min.replace(tzinfo=UTC)

    def is_due(self, now: datetime) -> bool:
        has_something_to_check = self.website or self.dish_count  # a menu has an address too
        if self.state is State.DELETED or not has_something_to_check:
            return False
        match self.last_check:
            case None:
                return True
            case Running(started_at):
                return now - started_at >= ABANDONED_AFTER
            case Found(started_at, finder_version):
                better_way = finder_version < FINDER_VERSION and self.dish_count < FEW_DISHES
                wait = READ_OLD_AGAIN_AFTER if self._is_day_to_read_old(now) else CHECK_AGAIN_AFTER
                return better_way or now - started_at >= wait
            case Failed(started_at, reason, finder_version=finder_version) as failed:
                is_old_unread = self._is_day_to_read_old(now) and reason is Reason.NO_MENU
                wait = READ_OLD_AGAIN_AFTER if is_old_unread else failed.retry_after
                return finder_version < FINDER_VERSION or now - started_at >= wait

    def _is_day_to_read_old(self, now: datetime) -> bool:
        return self.has_old_reading and self.id.int % SPREAD_OLD_OVER == now.toordinal() % SPREAD_OLD_OVER
