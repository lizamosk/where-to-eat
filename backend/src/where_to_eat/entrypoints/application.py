from collections.abc import Callable
from datetime import UTC, datetime
from functools import cached_property, partial

import httpx2

from where_to_eat.adapters.ai import Ai
from where_to_eat.adapters.overture import ReadOverture, read_newest, read_places
from where_to_eat.adapters.postgres.cities import Cities
from where_to_eat.adapters.postgres.database import open_pool
from where_to_eat.adapters.postgres.dishes import DishIndex
from where_to_eat.adapters.postgres.history import History
from where_to_eat.adapters.postgres.imports import Imports
from where_to_eat.adapters.postgres.listings import Listings
from where_to_eat.adapters.postgres.locks import Locks
from where_to_eat.adapters.postgres.restaurants import Restaurants
from where_to_eat.adapters.websites import Resolve, Websites, addresses_of
from where_to_eat.application.check_restaurant import CheckRestaurant
from where_to_eat.application.discover import Discover
from where_to_eat.application.find_website import FindWebsite
from where_to_eat.application.import_places import ImportPlaces
from where_to_eat.application.read_menus import ReadMenus
from where_to_eat.application.run_job import RunJob
from where_to_eat.application.work import Sources, Work
from where_to_eat.entrypoints.settings import Settings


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
        self._ai = Ai(settings.ai_api_key, settings.ai_model, ai)
        self._clock = clock
        self._pool = open_pool(settings.database_url)
        self._websites = Websites(websites, resolve)
        self._find_website = FindWebsite(Websites(websites, resolve, max_seconds=20))  # most guesses are wrong
        self.restaurants = Restaurants(self._pool)
        self.cities = Cities(self._pool)
        self.dishes = DishIndex(self._pool)
        self._history = History(self._pool)
        self._sources: Sources = {"overture": partial(read_places, overture)}

    @cached_property
    def discover(self) -> Discover:
        return Discover(self.cities, self.dishes, self._ai, self._history, self._clock)

    @cached_property
    def check_restaurant(self) -> CheckRestaurant:
        locks = Locks(self._settings.database_url)
        return CheckRestaurant(self.restaurants, self._websites, self._ai, self._clock, locks)

    @cached_property
    def import_places(self) -> ImportPlaces:
        listings, workers = Listings(self._pool), self._settings.max_workers
        return ImportPlaces(self.restaurants, listings, self.cities, self._find_website, self._clock, workers)

    @cached_property
    def read_menus(self) -> ReadMenus:
        return ReadMenus(self.restaurants, self.check_restaurant, self._ai, self._clock, self._settings.max_workers)

    @cached_property
    def work(self) -> Work:
        run_job = RunJob(self._history, self._clock)
        imports = Imports(self._pool)
        return Work(self._sources, imports, self.import_places, self.read_menus, run_job, self._clock)

    def close(self) -> None:
        self._pool.close()
