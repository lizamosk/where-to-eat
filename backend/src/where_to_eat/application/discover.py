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


class UnknownCity(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Discovery:
    places: list[PlaceWithDishes]
    similar: tuple[str, ...]
    maybe: list[Place]  # found by name, we have not read their menus


@dataclass
class _Answer:
    """What the AI answered to one search text. None until it has, so a failure is asked again."""

    query: DishQuery | None = None


class Discover:
    def __init__(
        self, cities: Cities, dishes: DishIndex, reader: Ai, history: History, clock: Callable[[], datetime]
    ) -> None:
        self._cities = cities
        self._dishes = dishes
        self._reader = reader
        self._history = history
        self._clock = clock
        self._answer_to = lru_cache(maxsize=500)(lambda _words: _Answer())

    def __call__(self, dish: str, city_name: str) -> Discovery:
        started_at = self._clock()
        facts: dict[str, object] = {"ai_model": self._reader.model_name}
        try:
            discovery = self._search(dish, city_name, facts)
            result = result_of(discovery.places, discovery.maybe)
            return discovery
        except BaseException as error:
            facts["error"] = error_name(error)
            result = _result_of_error(error)
            raise
        finally:
            self._history.add_search(city_name, dish, result, facts, started_at, self._clock())

    def _search(self, dish: str, city_name: str, facts: dict[str, object]) -> Discovery:
        city = self._cities.find(city_name)
        if not city:
            raise UnknownCity("We don't know this city. GET /cities has the list")
        facts["city_id"] = str(city.id)
        query = self._understand(" ".join(dish.lower().split()), facts)
        facts["words"] = asdict(query)
        places = best_first(self._dishes.find_dishes(query, city))
        maybe = self._dishes.places_by_name(query, city, MAX_MAYBE)
        facts |= {
            "dishes": dishes_by_match(places),
            "places": len(places),
            "maybe": len(maybe),
            "restaurant_ids": [str(place.id) for place in places],
        }
        return Discovery(places=places, similar=query.similar, maybe=maybe)

    def _understand(self, words: str, facts: dict[str, object]) -> DishQuery:
        answer = self._answer_to(words)
        query = answer.query  # once: another thread can fill it in while we ask
        facts["remembered"] = query is not None
        if query is None:
            usage, started_at = Usage(), self._clock()
            try:
                query = answer.query = self._reader.understand(words, usage)
            finally:
                facts |= {
                    "ai_ms": milliseconds(started_at, self._clock()),
                    "input_tokens": usage.input_tokens,
                    "output_tokens": usage.output_tokens,
                }
        return query


def _result_of_error(error: BaseException) -> SearchResult:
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
