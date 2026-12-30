from uuid import uuid7

import pytest

from where_to_eat.domain.dish import Dish
from where_to_eat.domain.geography import Coordinates
from where_to_eat.domain.search import (
    DishQuery,
    FoundDish,
    Match,
    NotADish,
    Place,
    PlaceWithDishes,
    SearchResult,
    best_first,
    dishes_by_match,
    result_of,
)


def understood(typed, groups=(), diets=(), similar=(), cooking=()):
    return DishQuery.understood(typed, groups, "", diets, cooking, similar)


@pytest.mark.parametrize(
    ("typed", "diet"),
    [
        ("vegan burger", "vegan"),
        ("hamburguesa vegana", "vegan"),
        ("plato vegano", "vegan"),
        ("pizza vegetariana", "vegetarian"),
        ("veggie burger", "vegetarian"),
        ("pizza sin gluten", "gluten free"),
        ("pizza without gluten", "gluten free"),
        ("gluten-free pizza", "gluten free"),
        ("lactose free cake", "lactose free"),
    ],
)
def test_diet_that_the_ai_missed(typed, diet):
    food = [("burger",)]
    assert [group[0] for group in understood(typed, food).diets] == [diet]
    assert understood(typed, food, [("plant based", diet)]).diets == (("plant based", diet),)  # no second group


def test_diet_in_the_wrong_list():
    groups = [("vegetarian", "vegan"), ("burger", "veggie burger"), ()]
    query = understood("vegetarian burger", groups)
    assert (query.groups, query.diets) == ((groups[1],), (groups[0],))


def test_cooking_in_the_wrong_list():
    rice, fried = ("rice",), ("fried", "deep-fried")
    query = understood("fried rice", [("fried",), rice], cooking=[fried, ()])
    assert (query.groups, query.cooking) == ((rice,), (fried,))


def test_not_a_dish():
    with pytest.raises(NotADish):
        understood("abcde")


def test_at_most_five_similar():
    assert understood("a", [("a",)], similar=("", " ", *"bcdefg")).similar == tuple("bcdef")


def found(name, *matches):
    place = Place(name, Coordinates(39, 0), None)
    dish = Dish("a", "a")
    return PlaceWithDishes(uuid7(), place, "https://a.example", tuple(FoundDish(dish, match) for match in matches))


def kept(*places):
    return [(one.place.name, [dish.match for dish in one.dishes]) for one in best_first(places)]


def test_weak_matches_only_without_a_real_one():
    weak = found("Weak", Match.PARTIAL, Match.ALTERNATIVE, Match.NEAR)
    assert kept(weak) == [("Weak", [Match.ALTERNATIVE, Match.NEAR, Match.PARTIAL])]
    places = [weak, found("Only near", Match.NEAR), found("Similar", Match.SIMILAR), found("Exact", Match.EXACT)]
    assert kept(*places) == [("Exact", [Match.EXACT]), ("Similar", [Match.SIMILAR]), ("Weak", [Match.ALTERNATIVE])]


def places(*names, latitude=39.4):
    return [Place(name, Coordinates(latitude + i / 100, -0.36), None) for i, name in enumerate(names)]


def test_words_in_a_restaurants_name():
    acai, bowl, vegan = ("acai",), ("bowl", "poke"), ("vegan",)
    assert DishQuery((acai, bowl), main="bowl").restaurant_name_groups == (acai,)
    assert DishQuery((bowl,), main="bowl").restaurant_name_groups == (bowl,)
    assert DishQuery((acai, bowl), main="bowl", diets=(vegan,)).restaurant_name_groups == (acai, vegan)
    fried, rice = ("fried",), ("rice",)
    assert DishQuery((rice,), main="rice", cooking=(fried,)).restaurant_name_groups == (rice,)
    assert DishQuery((), diets=(vegan,), cooking=(fried,)).restaurant_name_groups == (vegan,)
    assert DishQuery((), cooking=(fried,)).restaurant_name_groups == (fried,)


@pytest.mark.parametrize(
    ("places", "maybe", "result"),
    [
        ([found("Cafe", Match.PARTIAL), found("Cafe", Match.EXACT)], [], SearchResult.FOUND),
        ([found("Cafe", Match.SIMILAR)], places("Cafe"), SearchResult.FOUND),
        ([found("Cafe", Match.ALTERNATIVE, Match.NEAR, Match.PARTIAL)], places("Cafe"), SearchResult.WEAK_ONLY),
        ([], places("Cafe"), SearchResult.MAYBE_ONLY),
        ([], [], SearchResult.NOTHING),
    ],
)
def test_result_of_a_search(places, maybe, result):
    assert result_of(places, maybe) is result


def test_dishes_by_match():
    places = [found("Cafe", Match.EXACT, Match.NEAR), found("Cafe", Match.EXACT)]
    assert dishes_by_match(places) == {"exact": 2, "similar": 0, "alternative": 0, "near": 1, "partial": 0}
