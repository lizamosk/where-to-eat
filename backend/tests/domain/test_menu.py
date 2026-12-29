from uuid import uuid7

import pytest
from hypothesis import given
from hypothesis import strategies as st

from where_to_eat.domain.dish import Dish, Money
from where_to_eat.domain.menu import InvalidMenu, Menu, is_in_foreign_money, without_repeats

BIG = ("Sopa", "Paella", "Tortilla", "Pollo", "Flan", "Gazpacho")


def menu_of(*names, price=None, page_hash=None, more=()):
    """A price is in whole euros."""
    money = None if price is None else Money(price * 100, "EUR")
    key = uuid7()
    dishes = (*(Dish(name, name, price=money) for name in names), *more)
    return Menu(key, "https://a.example/", page_hash or str(key), dishes)


@pytest.mark.parametrize("change", [{"url": "menu.pdf"}, {"url": "ftp://a.example"}, {"page_hash": ""}, {"dishes": ()}])
def test_invalid_menu(change):
    valid = {"id": uuid7(), "url": "https://a.example", "page_hash": "x", "dishes": (Dish("a", "a"),)}
    Menu(**valid)
    with pytest.raises(InvalidMenu):
        Menu(**valid | change)


def test_bigger_menu_stays():
    small, big, other = menu_of("SÓPA!", "paella"), menu_of(*BIG), menu_of("Tarta")
    assert without_repeats([small, other, big]) == (other, big)
    assert without_repeats([big, small]) == (big,)
    more = menu_of(*BIG, "Tarta")  # most of its dishes are in big, but it has more
    assert without_repeats([big, more]) == (more,)
    twin = menu_of(*BIG)
    assert without_repeats([big, twin]) == (big,)
    small, big = menu_of(*BIG[:5], price=5), menu_of(*BIG, price=5)
    assert without_repeats([small, big]) == (big,)


def test_translation_has_the_same_prices():
    def priced(*names):
        return menu_of(more=[Dish(name, name, price=Money(500 + i, "EUR")) for i, name in enumerate(names)])

    spanish, english = priced(*BIG), priced("Soup", "Rice", "Omelette", "Chicken", "Custard", "Cold soup")
    assert without_repeats([spanish, english]) == (spanish,)


@pytest.mark.parametrize(("price", "left"), [(14, 2), (None, 1)])
def test_set_lunch_with_its_own_price_is_kept(price, left):
    title = "Menú del día"
    lunch = menu_of(*BIG[:4], price=5, more=[Dish(title, title, price=price and Money(price * 100, "EUR"))])
    assert len(without_repeats([lunch, menu_of(*BIG, price=5)])) == left


def test_priced_menu_is_kept_next_to_a_big_one_without_prices():
    small, big = menu_of("Sopa", "Paella", price=5), menu_of(*BIG)
    assert without_repeats([small, big]) == (small, big)


@pytest.mark.parametrize(("shared", "left"), [(79, 2), (80, 1)])
def test_shared_names(shared, left):
    one = menu_of(*(f"Dish {i}" for i in range(shared)), *(f"Own {i}" for i in range(100 - shared)))
    other = menu_of(*(f"Dish {i}" for i in range(101)))
    assert len(without_repeats([one, other])) == left


@given(st.lists(st.lists(st.sampled_from(BIG), min_size=1).map(lambda names: menu_of(*names)), max_size=6))
def test_repeats_leave_nothing_to_remove(menus):
    once = without_repeats(menus)
    assert without_repeats(once) == once and set(once) <= set(menus) and bool(once) == bool(menus)


@pytest.mark.parametrize(
    ("currency", "country", "is_foreign"),
    [("USD", "ES", True), ("SEK", "ES", True), ("SEK", "SE", False), ("EUR", "SE", False), (None, "ES", False)],
)
def test_foreign_money(currency, country, is_foreign):
    dish = Dish("a", "a", price=currency and Money(100, currency))
    assert is_in_foreign_money([dish], country) == is_foreign
