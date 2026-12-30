from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from functools import cached_property, partial

import httpx2

from where_to_eat.adapters.ai import Ai
from where_to_eat.adapters.overture import ReadOverture, read_newest, read_places
from where_to_eat.adapters.postgres.cities import Cities
from where_to_eat.adapters.postgres.database import open_pool
from where_to_eat.adapters.postgres.dishes import DishIndex
from where_to_eat.adapters.postgres.history import History
from where_to_eat.adapters.postgres.listings import Listings
from where_to_eat.adapters.postgres.locks import Locks
from where_to_eat.adapters.postgres.restaurants import Restaurants
from where_to_eat.adapters.websites import Resolve, Websites, addresses_of
from where_to_eat.application.check_menus import CheckMenus
from where_to_eat.application.discover import Discover
from where_to_eat.application.import_places import ImportPlaces
from where_to_eat.application.read_menus import ReadMenus
from where_to_eat.application.run_job import RunJob
from where_to_eat.domain.listing import Listing
from where_to_eat.entrypoints.settings import BadSettings, Settings


def system_clock() -> datetime:
    return datetime.now(UTC)


class Application:
    """The arguments after the settings are the outside world: tests replace only these."""

    def __init__(
        self,
        settings: Settings,
        *,
        websites: httpx2.BaseTransport | None = None,
        resolve: Resolve = addresses_of,
        ai: httpx2.AsyncBaseTransport | None = None,
        overture: ReadOverture = read_newest,
        clock: Callable[[], datetime] = system_clock,
    ) -> None:
        self._settings = settings
        self._ai_transport = ai
        self._clock = clock
        self._pool = open_pool(settings.database_url)
        self._websites = Websites(websites, resolve)
        self.restaurants = Restaurants(self._pool)
        self.cities = Cities(self._pool)
        self.dishes = DishIndex(self._pool)
        self._history = History(self._pool)
        self.sources: dict[str, Callable[[], Iterable[Listing]]] = {"overture": partial(read_places, overture)}

    @cached_property
    def _ai(self) -> Ai:
        settings = self._settings
        if not settings.ai_api_key:
            raise BadSettings("AI_API_KEY must be set")
        return Ai(settings.ai_api_key, settings.ai_model, self._ai_transport)

    @cached_property
    def discover(self) -> Discover:
        return Discover(self.cities, self.dishes, self._ai, self._history, self._clock)

    @cached_property
    def check_menus(self) -> CheckMenus:
        locks = Locks(self._settings.database_url)
        return CheckMenus(self.restaurants, self._websites, self._ai, self._clock, locks)

    @cached_property
    def import_places(self) -> ImportPlaces:
        return ImportPlaces(self.restaurants, Listings(self._pool), self.cities)

    @cached_property
    def read_menus(self) -> ReadMenus:
        return ReadMenus(self.restaurants, self.check_menus, self._clock, self._settings.max_workers)

    @cached_property
    def run_job(self) -> RunJob:
        return RunJob(self._history, self._clock)

    def close(self) -> None:
        self._pool.close()
