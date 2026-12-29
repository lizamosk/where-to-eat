from dataclasses import dataclass
from functools import lru_cache

from where_to_eat.adapters.ai import Ai
from where_to_eat.adapters.postgres.cities import Cities
from where_to_eat.adapters.postgres.dishes import DishIndex
from where_to_eat.domain.errors import DomainError
from where_to_eat.domain.search import DishQuery, Place, PlaceWithDishes, best_first

MAX_MAYBE = 30


class UnknownCity(DomainError):
    pass


@dataclass(frozen=True, slots=True)
class Discovery:
    places: list[PlaceWithDishes]
    similar: tuple[str, ...]
    maybe: list[Place]  # found by name, we have not read their menus


class Discover:
    def __init__(self, cities: Cities, dishes: DishIndex, reader: Ai) -> None:
        self._cities = cities
        self._dishes = dishes
        self._understand = lru_cache(maxsize=500)(reader.understand)

    def __call__(self, dish: str, city_name: str) -> Discovery:
        city = self._cities.find(city_name)
        if not city:
            raise UnknownCity("We don't know this city. GET /cities has the list")
        query: DishQuery = self._understand(" ".join(dish.replace("\0", "").lower().split()))
        return Discovery(
            places=best_first(self._dishes.find_dishes(query, city)),
            similar=query.similar,
            maybe=self._dishes.places_by_name(query, city, MAX_MAYBE),
        )
