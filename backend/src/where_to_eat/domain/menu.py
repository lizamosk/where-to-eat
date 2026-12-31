from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from where_to_eat.domain.dish import Dish
from where_to_eat.domain.names import letters

READER_VERSION = 2  # of the AI model and its instructions. Raised, all menus are paid again: see AGENTS.md first
TRUST_ADDRESS_FOR = timedelta(days=1)  # or branches would copy old dishes from each other forever
FEW_DISHES = 5  # a menu with fewer can be only a teaser: we look further

# Countries of our cities without the euro. A new country needs a line here, or its menus are refused
CURRENCIES = {
    "AL": "ALL", "BA": "BAM", "CH": "CHF", "CZ": "CZK", "DK": "DKK", "GB": "GBP", "HU": "HUF", "IS": "ISK",
    "MD": "MDL", "MK": "MKD", "NO": "NOK", "PL": "PLN", "RO": "RON", "RS": "RSD", "SE": "SEK", "TR": "TRY",
}  # fmt: skip


class InvalidMenu(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Menu:
    id: UUID
    url: str
    page_hash: str  # of the menu part of the page: the same hash is the same menu
    dishes: tuple[Dish, ...]
    reader_version: int = READER_VERSION
    language: str | None = None  # of the original names, ISO 639-1

    def __post_init__(self) -> None:
        if not self.url.startswith(("https://", "http://")):
            raise InvalidMenu(f"address {self.url!r}")
        if not self.page_hash:
            raise InvalidMenu("no page hash")
        if not self.dishes:
            raise InvalidMenu(f"no dishes on {self.url}")

    @property
    def is_current(self) -> bool:
        return self.reader_version == READER_VERSION

    def is_same_as(self, other: Menu) -> bool:
        """Also in another language: the prices are the same."""
        if self.page_hash == other.page_hash:
            return True
        prices, others = self._prices(), other._prices()
        longer = max(prices.total(), others.total())
        return min(prices.total(), others.total()) >= 5 and (prices & others).total() >= 0.8 * longer

    def is_part_of(self, other: Menu) -> bool:
        """Most of its dishes are in the other one, which has no fewer dishes or prices. And no price is lost."""
        mine, theirs = self._names(), other._names()
        return (
            bool(mine)
            and 5 * len(mine & theirs) >= 4 * len(mine)
            and not any(_costs(dish) and letters(dish.original_name) not in theirs for dish in self.dishes)
            and len(self.dishes) <= len(other.dishes)
            and sum(map(_costs, self.dishes)) <= sum(map(_costs, other.dishes))
        )

    def _names(self) -> set[str]:
        return {letters(dish.original_name) for dish in self.dishes} - {""}

    def _prices(self) -> Counter[int]:
        return Counter(dish.price.cents for dish in self.dishes if dish.price and dish.price.cents)


def _costs(dish: Dish) -> bool:
    return dish.price is not None and dish.price.cents > 0


def without_repeats(menus: Iterable[Menu]) -> tuple[Menu, ...]:
    """In the same order. Of a menu and a part of it the bigger one stays, else the first one."""
    result: list[Menu] = []
    for menu in menus:
        if not any(menu.is_part_of(kept) or (menu.is_same_as(kept) and not kept.is_part_of(menu)) for kept in result):
            result = [kept for kept in result if not kept.is_part_of(menu)] + [menu]
    return tuple(result)


def has_few_dishes(menus: Iterable[Menu]) -> bool:
    return sum(len(menu.dishes) for menu in without_repeats(menus)) < FEW_DISHES


def is_in_foreign_money(dishes: Sequence[Dish], country: str) -> bool:
    """Dollars in Valencia: an example menu, or a restaurant with the same name. Euros are used everywhere."""
    currencies = Counter(dish.price.currency for dish in dishes if dish.price)
    return bool(currencies) and currencies.most_common(1)[0][0] not in ("EUR", CURRENCIES.get(country))
