import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from where_to_eat.domain.dish import CURRENCY, MAX_CENTS, Allergen, Diet, Dish, Money, possible_diets

SYMBOLS = {"€": "EUR", "£": "GBP"}
SET_MENU = re.compile(r"\b(set|tasting|lunch) menu\b", re.I)


@dataclass(frozen=True, slots=True)
class ClaimedDish:
    name: str
    original_name: str
    ingredients: tuple[str, ...] = ()
    price: float | None = None
    currency: str | None = None
    allergens: frozenset[Allergen] = frozenset()
    diets: frozenset[Diet] = frozenset()


@dataclass(frozen=True, slots=True)
class Reading:
    dishes: tuple[ClaimedDish, ...]
    restaurant_name: str | None = None
    language: str | None = None

    def believed_dishes(self, text: str | None) -> tuple[Dish, ...]:
        """Text is what the AI saw, None if it also saw pictures: those we can't check."""
        dishes = self.dishes if text is None else [dish for dish in self.dishes if _is_written(dish, text)]
        numbers = None if text is None else _numbers(text)
        usual = _usual_currency(dishes)  # a dish without a currency has that of the others
        prices = [dish.price if numbers is None or dish.price in numbers else None for dish in dishes]
        copied = _price_of_the_set_menu(prices, usual)
        result: list[Dish] = []
        for dish, price in zip(dishes, prices, strict=True):
            if not (name := clean(dish.name)):
                continue
            result.append(
                Dish(
                    name=name,
                    original_name=clean(dish.original_name) or name,
                    ingredients=tuple(text for ingredient in dish.ingredients if (text := clean(ingredient))),
                    price=None
                    if price == copied and not SET_MENU.search(name)
                    else _money(price, _currency_code(dish.currency) or usual),
                    allergens=dish.allergens,
                    diets=possible_diets(dish.diets, dish.allergens),
                )
            )
        return tuple(result)

    @property
    def language_code(self) -> str | None:
        code = clean(self.language).lower()
        return code if re.fullmatch("[a-z]{2}", code) else None

    @property
    def name_on_menu(self) -> str | None:
        return " ".join(clean(self.restaurant_name).split())[:200] or None


def clean(text: str | None) -> str:
    return (text or "").replace("\0", "").strip()  # Postgres can't save this character, and PDFs can have it


def _is_written(dish: ClaimedDish, text: str) -> bool:
    text = " ".join(text.split()).casefold()
    name = " ".join(dish.original_name.split()).casefold()
    return name in text or all(part in text for part in name.split(": "))  # "Gyozas: pollo", see the instructions


def _numbers(text: str) -> set[float]:
    return {float(number.replace(",", ".")) for number in re.findall(r"\d+(?:[.,]\d{1,2})?", text)}


def _currency_code(text: str | None) -> str | None:
    code = SYMBOLS.get(clean(text), clean(text).upper())
    return code if CURRENCY.fullmatch(code) else None


def _usual_currency(dishes: Sequence[ClaimedDish]) -> str | None:
    codes = Counter(code for dish in dishes if (code := _currency_code(dish.currency)))
    return codes.most_common(1)[0][0] if codes else None


def _money(price: float | None, currency: str | None) -> Money | None:
    """None also for 12 of an unknown currency, and for a number that can't be a price."""
    if price is None or currency is None or not 0 <= price * 100 < MAX_CENTS - 1:
        return None
    return Money(round(price * 100), currency)


def _price_of_the_set_menu(prices: Sequence[float | None], currency: str | None) -> float | None:
    """The price that the AI copied from a set menu to each of its courses.

    shortcut: only euros, 18 is too low or too high for other money. Add limits when we read menus there.
    """
    counts = Counter(price for price in prices if price)
    if not counts or currency != "EUR":
        return None
    price, count = counts.most_common(1)[0]
    return price if price >= 18 and count >= 5 and count * 2 >= len(prices) else None
