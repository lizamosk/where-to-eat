import pytest
from hypothesis import given
from hypothesis import strategies as st

from where_to_eat.domain.dish import (
    RULED_OUT_BY,
    Allergen,
    Diet,
    Dish,
    InvalidDish,
    InvalidMoney,
    Money,
    possible_diets,
)
from where_to_eat.domain.geography import Coordinates, InvalidCoordinates


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [(90.1, 0), (-91, 0), (0, 180.1), (0, -181), (float("nan"), 0), (0, float("nan")), (float("inf"), 0), (394, 0)],
)
def test_invalid_coordinates(latitude, longitude):
    with pytest.raises(InvalidCoordinates):
        Coordinates(latitude, longitude)


@given(st.floats(-90, 90), st.floats(-180, 180))
def test_valid_coordinates(latitude, longitude):
    assert Coordinates(latitude, longitude).latitude == latitude


@pytest.mark.parametrize(("cents", "currency"), [(-1, "EUR"), (100_000_000, "EUR"), (1, "€"), (1, "eur"), (1, "")])
def test_invalid_money(cents, currency):
    with pytest.raises(InvalidMoney):
        Money(cents, currency)


@pytest.mark.parametrize("name", ["", "  "])
def test_a_dish_needs_a_name(name):
    with pytest.raises(InvalidDish):
        Dish(name, "Sopa")
    with pytest.raises(InvalidDish):
        Dish("Soup", name)


@pytest.mark.parametrize(
    ("diet", "allergens", "fits"),
    [
        (Diet.GLUTEN_FREE, {Allergen.GLUTEN}, False),
        *[(Diet.VEGAN, {one}, False) for one in map(Allergen, ("milk", "eggs", "fish", "crustaceans", "molluscs"))],
        *[(Diet.VEGETARIAN, {one}, False) for one in map(Allergen, ("fish", "crustaceans", "molluscs"))],
        (Diet.VEGETARIAN, {Allergen.MILK, Allergen.EGGS}, True),
        (Diet.DAIRY_FREE, {Allergen.MILK}, False),
        (Diet.LACTOSE_FREE, {Allergen.MILK}, True),
        (Diet.VEGAN, {Allergen.GLUTEN}, True),
    ],
)
def test_diet_against_allergens(diet, allergens, fits):
    allergens = frozenset(allergens)
    assert possible_diets({diet}, allergens) == ({diet} if fits else set())
    if fits:
        Dish("x", "x", allergens=allergens, diets=frozenset({diet}))
    else:
        with pytest.raises(InvalidDish):
            Dish("x", "x", allergens=allergens, diets=frozenset({diet}))


def test_not_checked_allergens_rule_nothing_out():
    assert Dish("x", "x", diets=frozenset({Diet.VEGAN})).allergens is None


@given(st.frozensets(st.sampled_from(Diet)), st.frozensets(st.sampled_from(Allergen)))
def test_possible_diets_always_make_a_valid_dish(diets, allergens):
    kept = possible_diets(diets, allergens)
    Dish("x", "x", allergens=allergens, diets=kept)
    assert kept <= diets and all(RULED_OUT_BY[diet] & allergens for diet in diets - kept)
