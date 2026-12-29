import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from enum import IntEnum, StrEnum
from uuid import UUID

from where_to_eat.domain.dish import Dish
from where_to_eat.domain.geography import Address, Coordinates

# How a diet can be typed, and the words a dish name must have then. Dish names are in English.
DIETS: list[tuple[str, tuple[str, ...]]] = [
    (r"vegan[oa]?s?|plant[- ]based", ("vegan", "plant based")),
    (r"vegetarian[oa]?s?|veggie", ("vegetarian", "veggie", "vegan")),
    (r"gluten[- ]free|(sin|without|no) gluten|cel[ií]ac[oa]?s?", ("gluten free", "celiac")),
    (r"lactose[- ]free|(sin|without|no) (lactose|lactosa)", ("lactose free", "dairy free")),
    (r"dairy[- ]free|(sin|without|no) (dairy|l[aá]cteos)", ("dairy free", "lactose free")),
]
DIET = re.compile("|".join(pattern for pattern, _ in DIETS), re.I)

type Words = tuple[str, ...]  # the user's own word, then its synonyms


class NotADish(Exception):
    pass


@dataclass(frozen=True, slots=True)
class DishQuery:
    groups: tuple[Words, ...]  # a dish must have one word of each
    main: str = ""  # first word of the group that is the kind of dish
    wider: Words = ()  # the family of each food that is not main
    diets: tuple[Words, ...] = ()
    cooking: tuple[Words, ...] = ()  # how the food is prepared, like "fried"
    similar: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not (self.groups or self.diets or self.cooking):  # no words would match every dish
            raise NotADish("This does not look like a dish")
        if not all((*self.groups, *self.diets, *self.cooking)):
            raise ValueError("an empty group of words")

    @property
    def main_groups(self) -> tuple[Words, ...]:
        return tuple(group for group in self.groups if self.main in group)

    @classmethod
    def understood(
        cls,
        typed: str,
        groups: Iterable[Words],
        main: str,
        diets: Iterable[Words],
        cooking: Iterable[Words],
        similar: Words,
    ) -> DishQuery:
        """The AI can put a diet in the wrong list, or forget it. Then we would offer food the user can't eat."""
        cooking = tuple(group for group in cooking if group)
        cooked = {plain(word) for group in cooking for word in group}  # it can also put these with the food
        groups = [group for group in groups if group and plain(group[0]) not in cooked]
        wanted = [group for group in diets if group] + [group for group in groups if DIET.fullmatch(group[0])]
        for pattern, words in DIETS:
            if re.search(rf"\b({pattern})\b", typed, re.I) and not any(words[0] in map(plain, g) for g in wanted):
                wanted = [group for group in wanted if not re.fullmatch(pattern, group[0], re.I)] + [words]
        food = tuple(group for group in groups if not DIET.fullmatch(group[0]))
        similar = tuple(phrase for phrase in similar if phrase.strip())[:5]
        return cls(food, main, diets=tuple(wanted), cooking=cooking, similar=similar)

    @property
    def restaurant_name_groups(self) -> tuple[Words, ...]:
        """A restaurant with one word of each in its name may serve the dish. "acai bowl": acai, a bowl can be anything."""
        food = tuple(group for group in self.groups if group not in self.main_groups) or self.main_groups
        return (*food, *self.diets) or self.cooking  # "fried rice" is not "Fried Chicken"


def plain(word: str) -> str:
    return word.lower().replace("-", " ")


class Match(IntEnum):
    """Best first."""

    EXACT = 0  # the user's own words
    SIMILAR = 1  # synonyms
    ALTERNATIVE = 2  # one of the similar dishes
    NEAR = 3  # tiramisu with other fruit, for "berry tiramisu"
    PARTIAL = 4  # any tiramisu


@dataclass(frozen=True, slots=True)
class FoundDish:
    dish: Dish
    match: Match


@dataclass(frozen=True, slots=True)
class Place:
    name: str
    location: Coordinates
    address: Address | None


@dataclass(frozen=True, slots=True)
class PlaceWithDishes:
    id: UUID
    place: Place
    menu_url: str
    dishes: tuple[FoundDish, ...]


def best_first(places: Iterable[PlaceWithDishes]) -> list[PlaceWithDishes]:
    """With a real match anywhere, the weak ones are dropped."""
    places = list(places)
    if _has_real_match(places):
        places = [
            replace(place, dishes=tuple(dish for dish in place.dishes if dish.match <= Match.ALTERNATIVE))
            for place in places
        ]
    places = [
        replace(place, dishes=tuple(sorted(place.dishes, key=lambda dish: dish.match)))
        for place in places
        if place.dishes
    ]
    return sorted(places, key=lambda place: place.dishes[0].match)


def _has_real_match(places: Iterable[PlaceWithDishes]) -> bool:
    return any(dish.match <= Match.SIMILAR for place in places for dish in place.dishes)


class SearchResult(StrEnum):
    FOUND = "found"
    WEAK_ONLY = "weak_only"  # only similar dishes, or only the main food
    MAYBE_ONLY = "maybe_only"  # only restaurants whose menu we have not read
    NOTHING = "nothing"
    NOT_A_DISH = "not_a_dish"
    UNKNOWN_CITY = "unknown_city"
    AI_LIMIT = "ai_limit"
    AI_FAILED = "ai_failed"
    ERROR = "error"


def result_of(places: Sequence[PlaceWithDishes], maybe: Sequence[Place]) -> SearchResult:
    """Of a search that was answered."""
    if places:
        return SearchResult.FOUND if _has_real_match(places) else SearchResult.WEAK_ONLY
    return SearchResult.MAYBE_ONLY if maybe else SearchResult.NOTHING


def dishes_by_match(places: Iterable[PlaceWithDishes]) -> dict[str, int]:
    matches = Counter(dish.match for place in places for dish in place.dishes)
    return {match.name.lower(): matches[match] for match in Match}
