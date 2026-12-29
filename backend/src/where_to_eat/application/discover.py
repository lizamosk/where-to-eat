import logging
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from functools import lru_cache

from where_to_eat.adapters.ai import Ai, AiError, AiLimitReached, Usage
from where_to_eat.adapters.postgres.cities import Cities
from where_to_eat.adapters.postgres.dishes import DishIndex
from where_to_eat.adapters.postgres.history import History
from where_to_eat.domain.history import error_name, milliseconds
from where_to_eat.domain.search import (
    DishQuery,
    NotADish,
    Place,
    PlaceWithDishes,
    SearchResult,
    best_first,
    dishes_by_match,
    result_of,
)

MAX_MAYBE = 30
log = logging.getLogger(__name__)


class UnknownCity(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Discovery:
    places: list[PlaceWithDishes]
    similar: tuple[str, ...]
    maybe: list[Place]  # found by name, we have not read their menus


class Discover:
    def __init__(
        self, cities: Cities, dishes: DishIndex, reader: Ai, history: History, clock: Callable[[], datetime]
    ) -> None:
        self._cities = cities
        self._dishes = dishes
        self._reader = reader
        self._history = history
        self._clock = clock
        self._understand = lru_cache(maxsize=500)(self._ask_ai)
        self._asked = threading.local()  # .facts of this thread's search: a call of the AI adds its cost there

    def __call__(self, dish: str, city_name: str) -> Discovery:
        started_at = self._clock()
        facts: dict[str, object] = {"ai_model": self._reader.model_name}
        try:
            discovery = self._search(dish, city_name, facts)
        except BaseException as error:
            facts["error"] = error_name(error)
            self._save(city_name, dish, _failure(error), facts, started_at)
            raise
        self._save(city_name, dish, result_of(discovery.places, discovery.maybe), facts, started_at)
        return discovery

    def _search(self, dish: str, city_name: str, facts: dict[str, object]) -> Discovery:
        city = self._cities.find(city_name)
        if not city:
            raise UnknownCity("We don't know this city. GET /cities has the list")
        facts["city_id"] = str(city.id)
        self._asked.facts = facts
        query = self._understand(" ".join(dish.replace("\0", "").lower().split()))
        facts |= {"words": asdict(query), "remembered": "ai_ms" not in facts}
        places = best_first(self._dishes.find_dishes(query, city))
        maybe = self._dishes.places_by_name(query, city, MAX_MAYBE)
        facts |= {
            "dishes": dishes_by_match(places),
            "places": len(places),
            "maybe": len(maybe),
            "restaurant_ids": [str(place.id) for place in places],
        }
        return Discovery(places=places, similar=query.similar, maybe=maybe)

    def _ask_ai(self, dish: str) -> DishQuery:
        usage, started_at = Usage(), self._clock()
        try:
            return self._reader.understand(dish, usage)
        finally:
            self._asked.facts |= {
                "ai_ms": milliseconds(started_at, self._clock()),
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
            }

    def _save(self, city: str, dish: str, result: SearchResult, facts: dict[str, object], started_at: datetime) -> None:
        try:
            self._history.add_search(city, dish, result, facts, started_at, self._clock())
        except Exception:  # the user gets the answer also then
            log.exception("Could not save the search")


def _failure(error: BaseException) -> SearchResult:
    match error:
        case UnknownCity():
            return SearchResult.UNKNOWN_CITY
        case NotADish():
            return SearchResult.NOT_A_DISH
        case AiLimitReached():
            return SearchResult.AI_LIMIT
        case AiError():
            return SearchResult.AI_FAILED
        case _:
            return SearchResult.ERROR
