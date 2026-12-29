import re
from collections.abc import Set
from dataclasses import dataclass
from enum import StrEnum

from where_to_eat.domain.errors import DomainError

CURRENCY = re.compile(r"[A-Z]{3}")
MAX_CENTS = 100_000_000


class Allergen(StrEnum):
    """The 14 of the EU."""

    GLUTEN = "gluten"
    MILK = "milk"
    EGGS = "eggs"
    NUTS = "nuts"
    PEANUTS = "peanuts"
    FISH = "fish"
    CRUSTACEANS = "crustaceans"
    MOLLUSCS = "molluscs"
    SOY = "soy"
    SESAME = "sesame"
    MUSTARD = "mustard"
    CELERY = "celery"
    LUPIN = "lupin"
    SULPHITES = "sulphites"


class Diet(StrEnum):
    VEGAN = "vegan"
    VEGETARIAN = "vegetarian"
    GLUTEN_FREE = "gluten free"
    LACTOSE_FREE = "lactose free"
    DAIRY_FREE = "dairy free"


SEAFOOD = frozenset({Allergen.FISH, Allergen.CRUSTACEANS, Allergen.MOLLUSCS})
RULED_OUT_BY: dict[Diet, frozenset[Allergen]] = {
    Diet.VEGAN: SEAFOOD | {Allergen.MILK, Allergen.EGGS},
    Diet.VEGETARIAN: SEAFOOD,
    Diet.GLUTEN_FREE: frozenset({Allergen.GLUTEN}),
    Diet.LACTOSE_FREE: frozenset(),  # lactose free milk exists
    Diet.DAIRY_FREE: frozenset({Allergen.MILK}),
}


class InvalidMoney(DomainError):
    pass


class InvalidDish(DomainError):
    pass


@dataclass(frozen=True, slots=True)
class Money:
    cents: int
    currency: str  # ISO 4217: "EUR"

    def __post_init__(self) -> None:
        if not 0 <= self.cents < MAX_CENTS:
            raise InvalidMoney(f"{self.cents} cents")
        if not CURRENCY.fullmatch(self.currency):
            raise InvalidMoney(f"currency {self.currency!r}")


def possible_diets(diets: Set[Diet], allergens: Set[Allergen]) -> frozenset[Diet]:
    return frozenset(diet for diet in diets if RULED_OUT_BY[diet].isdisjoint(allergens))


@dataclass(frozen=True, slots=True)
class Dish:
    name: str  # English
    original_name: str  # as on the menu
    ingredients: tuple[str, ...] = ()  # English
    price: Money | None = None
    allergens: frozenset[Allergen] | None = None  # None: nobody checked, so it is not safe to say "none"
    diets: frozenset[Diet] | None = None  # only what the menu says

    def __post_init__(self) -> None:
        if not self.name.strip() or not self.original_name.strip():
            raise InvalidDish("a dish needs a name")
        if self.diets and self.allergens and possible_diets(self.diets, self.allergens) != self.diets:
            raise InvalidDish(f"{self.name}: {sorted(self.diets)} with {sorted(self.allergens)}")
