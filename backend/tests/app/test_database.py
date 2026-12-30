from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import psycopg
import pytest
from psycopg.errors import CheckViolation, NotNullViolation

from tests.domain.test_menu import menu_of
from where_to_eat.adapters.postgres.restaurants import DuplicateRestaurant, StaleRestaurant
from where_to_eat.domain.names import letters
from where_to_eat.domain.restaurant import Reason, start_check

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


def test_every_check_comes_back(world):
    cafe = world.add()
    seen = []

    def save(restaurant):
        world.app.restaurants.save(restaurant, world.get(cafe).last_check)
        assert world.get(cafe) == restaurant
        seen.append(world.checked(cafe))
        return restaurant

    def start():
        world.clock.later(days=1)
        restaurant = world.get(cafe)
        return save(replace(restaurant, last_check=start_check(restaurant.last_check, world.clock())))

    for problems in ({}, {Reason.BLOCKED: "403"}, {Reason.UNREACHABLE: "500"}, {Reason.NO_DOMAIN: "a.example"}):
        save(start().finish_check([], ["p"], problems))
    save(start().finish_check([menu_of("Soup")], [], {}))
    failed = save(start().fail_check(["q"], "AiError"))
    save(failed.change_website("https://b.example/"))
    results = ["no_menu", "blocked", "unreachable", "no_domain", "found", "error"]
    assert seen == [check for result in results for check in ("running", result)] + [None]


def test_late_save_is_refused(world):
    cafe = world.add()
    mine = world.get(cafe)
    theirs = replace(mine, name="Theirs", last_check=start_check(None, world.clock()))
    world.app.restaurants.save(theirs, None)
    with pytest.raises(StaleRestaurant):
        world.app.restaurants.save(replace(mine, name="Mine"), None)
    assert world.get(cafe) == theirs


def test_two_first_checks_at_the_same_moment(world):
    cafe = world.add()
    with ThreadPoolExecutor(1) as pool, psycopg.connect(world.database) as other:
        other.execute("SELECT 1 FROM restaurants WHERE id = %s FOR UPDATE", [cafe])
        ours = pool.submit(world.app.restaurants.save_check, cafe, None, start_check(None, world.clock()))
        with pytest.raises(TimeoutError):
            ours.result(timeout=0.5)
        other.execute(
            "INSERT INTO menu_checks (restaurant_id, state, started_at, attributes) "
            "VALUES (%s, 'running', now(), '{\"times_down\": 0}')",
            [cafe],
        )
        other.commit()
        with pytest.raises(StaleRestaurant):
            ours.result()


def test_a_check_that_ends_while_the_restaurant_is_loaded(world):
    cafe = world.add()
    with ThreadPoolExecutor(1) as pool, psycopg.connect(world.database) as other:
        other.execute("LOCK TABLE menu_checks")
        loading = pool.submit(world.get, cafe)
        with pytest.raises(TimeoutError):
            loading.result(timeout=0.5)
        other.execute(
            "INSERT INTO menu_checks (restaurant_id, state, started_at, attributes) "
            "VALUES (%s, 'found', now(), '{\"finder_version\": 1}')",
            [cafe],
        )
        other.commit()
        assert loading.result().last_check is None


def test_refused_save_changes_nothing(world):
    world.add("Next", website=None)
    cafe = world.add_with_menu("Cafe A", "Soup")
    before = world.get(cafe)
    with pytest.raises(DuplicateRestaurant):
        world.app.restaurants.save(replace(before, name="NEXT"), before.last_check)
    assert world.get(cafe) == before
