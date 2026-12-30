from dataclasses import replace

import pytest
from psycopg.errors import CheckViolation, NotNullViolation

from where_to_eat.adapters.postgres.restaurants import DuplicateRestaurant, StaleRestaurant
from where_to_eat.domain.names import letters
from where_to_eat.domain.restaurant import Checking, Problem, start_check

DISH = "INSERT INTO dishes (menu_id, name, name_original, {}) SELECT id, 'a', 'a', {} FROM menus"


@pytest.mark.parametrize(
    "query",
    [
        "UPDATE restaurants SET name = '  '",
        "UPDATE restaurants SET lat = 394",
        "UPDATE restaurants SET lng = -181",
        "UPDATE restaurants SET lat = 'NaN'",
        "UPDATE restaurants SET lat = NULL",
        "UPDATE restaurants SET website = 'ftp://a.example'",
        "UPDATE restaurants SET address = '\"a street\"'",
        "UPDATE menus SET url = 'menu.pdf'",
        "UPDATE cities SET country = 'Spain'",
        "UPDATE dishes SET name = ''",
        "UPDATE dishes SET name_original = ' '",
        DISH.format("price_cents, currency", "1, '€'"),
        DISH.format("price_cents, currency", "-1, 'EUR'"),
        DISH.format("ingredients", """'{"a": 1}'"""),
    ],
)
def test_tables_refuse_messy_data(world, query):
    world.add_with_menu("Cafe A", "Soup")
    with pytest.raises((CheckViolation, NotNullViolation)):
        world.sql(query)


def test_restaurant_can_be_deleted_with_its_menu(world):
    world.add_with_menu("Cafe A", "Soup")
    world.sql("DELETE FROM restaurants")
    assert world.sql("SELECT 1 FROM dishes") == []


@pytest.mark.parametrize(
    ("name", "latitude", "refused"),
    [
        ("Yummy Ramen", 39.4702, True),  # 20 meters
        ("YÚMMY  ramen!", 39.4702, True),
        ("Yummy Ramen", 39.4715, False),  # 170 meters: two branches of Saona are that close
        ("Yummy Ramen Bar", 39.4702, False),
    ],
)
def test_duplicates(world, name, latitude, refused):
    world.add("Yummy Ramen", at=(39.47, -0.37))
    if refused:
        with pytest.raises(DuplicateRestaurant):
            world.add(name, at=(latitude, -0.37))
    else:
        world.add(name, at=(latitude, -0.37))
    world.sql("DELETE FROM listings")
    world.add(name, at=(latitude, -0.37), city="Rome")


def test_name_key_is_the_same_in_python(world):
    for i, name in enumerate(("Café Dalí", "L'Hort Al Nu", "O´Peregrino", "Борщ", "ラーメン", "Straße 7", "Bar & Co.")):
        key = world.add(name, at=(i, 0))
        assert world.sql("SELECT name_key FROM restaurants WHERE id = %s", key) == [{"name_key": letters(name)}]


def test_every_status_comes_back(world):
    cafe = world.add()
    seen = []

    def save(restaurant):
        world.app.restaurants.save(restaurant, world.get(cafe).status)
        assert world.get(cafe) == restaurant
        seen.append(world.state(cafe))
        return restaurant

    def start():
        world.clock.later(days=1)
        restaurant = world.get(cafe)
        return save(replace(restaurant, status=start_check(restaurant.status, world.clock())))

    for problems in (set(), {Problem.BLOCKED}, {Problem.DOWN}, {Problem.NO_DOMAIN}, {Problem.NO_DOMAIN}):
        save(start().finish_check([], ["p"], problems))
    failed = save(start().fail_check(["q"]))
    save(failed.change_website("https://b.example/"))
    results = ["no_menu", "blocked", "unreachable", "unreachable", "website_gone", "error"]
    assert seen == [state for result in results for state in ("checking", result)] + ["new"]


def test_late_save_is_refused(world):
    cafe = world.add()
    mine = world.get(cafe)
    world.app.restaurants.save(replace(mine, name="Theirs", status=Checking(world.clock())), mine.status)
    with pytest.raises(StaleRestaurant):
        world.app.restaurants.save(replace(mine, name="Mine"), mine.status)
    assert world.get(cafe).name == "Theirs"


def test_refused_save_changes_nothing(world):
    world.add("Next", website=None)
    cafe = world.add_with_menu("Cafe A", "Soup")
    before = world.get(cafe)
    with pytest.raises(DuplicateRestaurant):
        world.app.restaurants.save(replace(before, name="NEXT"), before.status)
    assert world.get(cafe) == before
