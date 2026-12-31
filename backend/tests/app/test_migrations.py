import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb
from yoyo.exceptions import MigrationConflict

from tests.world import MIGRATIONS
from where_to_eat.adapters.postgres.database import migrate, open_pool
from where_to_eat.adapters.postgres.listings import Listings
from where_to_eat.adapters.postgres.restaurants import Restaurants
from where_to_eat.domain.dish import Diet
from where_to_eat.domain.restaurant import Failed, Found, Reason, State

AT = datetime(2026, 1, 1, tzinfo=UTC)


def add(conn, name, state="new", lat=39.4, website="https://a.example/", **attributes):
    [key] = conn.execute(
        "INSERT INTO restaurants (city_id, name, lat, lng, website, state, checked_at, attributes) "
        "SELECT id, %s, %s, %s, %s, %s, %s, %s FROM cities WHERE name = 'Valencia' RETURNING id",
        [
            name,
            lat,
            None if lat is None else -0.3,
            website,
            state,
            None if state in ("new", "no_website") else AT,
            Jsonb(attributes),
        ],
    ).fetchone()
    return key


def add_menu(conn, restaurant, hash_, *dishes, **attributes):
    [menu] = conn.execute(
        "INSERT INTO menus (restaurant_id, url, hash, attributes) VALUES (%s, 'https://a.example/', %s, %s) RETURNING id",
        [restaurant, hash_, Jsonb(attributes)],
    ).fetchone()
    for name, price, currency, allergens, diets in dishes:
        conn.execute(
            "INSERT INTO dishes (menu_id, name, name_original, price_cents, currency, allergens, diets) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            [menu, name, name, price, currency, Jsonb(allergens), Jsonb(diets)],
        )


@pytest.fixture
def empty(postgres):
    name = f"empty_{uuid4().hex}"
    with psycopg.connect(postgres, autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {name}")
    return f"{postgres.rsplit('/', 1)[0]}/{name}"


def test_copies_that_start_at_once(empty):
    with ThreadPoolExecutor(3) as threads:
        counts = list(threads.map(lambda _: migrate(empty, MIGRATIONS), range(3)))
    assert sorted(counts) == [0, 0, len(list(MIGRATIONS.glob("*.sql")))]


def test_start_after_a_copy_died_while_migrating(empty, tmp_path):
    migrate(empty, tmp_path)
    with psycopg.connect(empty) as conn:
        conn.execute("INSERT INTO yoyo_lock (locked, ctime, pid) VALUES (1, now(), 1)")
    assert migrate(empty, MIGRATIONS)


def test_two_migrations_with_the_same_number(empty, tmp_path):
    (tmp_path / "0001.first.sql").write_text("CREATE TABLE first ()")
    (tmp_path / "0001.second.sql").write_text("CREATE TABLE second ()")
    with pytest.raises(MigrationConflict, match="0001"):
        migrate(empty, tmp_path)
    with psycopg.connect(empty) as conn:
        assert conn.execute("SELECT to_regclass('first'), to_regclass('second')").fetchone() == (None, None)


def test_old_rows_can_be_loaded(empty, tmp_path):
    shutil.copy(MIGRATIONS / "0001.initial.sql", tmp_path)
    migrate(empty, tmp_path)
    with psycopg.connect(empty) as conn:
        new = add(conn, "New", "no_website", website=None)
        no_website = add(conn, "No website", "no_menu", website=None)
        no_page = add(conn, "No page", "no_menu", check_version=2)
        no_menu = add(conn, "No menu", "no_menu", check_version=2, not_menus=["2:abc"])
        closed = add(conn, "Closed")
        running = add(conn, "Running")
        blocked = add(conn, "Blocked", "blocked", check_version=2)
        down = add(conn, "Down", "unreachable", check_version=2)
        no_domain = add(conn, "No domain", "unreachable", check_version=2, no_domain_since=AT.isoformat())
        stuck = add(conn, "Stuck", "checking", no_domain_since=AT.isoformat())
        gone = add(conn, "Gone", "website_gone", no_domain_since=AT.isoformat())
        empty_menu = add(conn, "Empty", "ready")
        ready = add(conn, "Ready", "ready", check_version=2, not_menus=["2:abc", "junk"])
        nowhere = add(conn, "Nowhere", "ready", lat=None)
        diets = ["vegan", "vegetarian", "gluten free", "dairy free", "lactose free"]
        add_menu(
            conn,
            ready,
            "h1",
            ("Cake", None, "EUR", ["milk", "gluten", "fish"], diets),
            ("Gold", 100_000_000, "EUR", [], ["vegan"]),
            version=2,
            language="es",
        )
        add_menu(conn, ready, "no dishes")
        add_menu(conn, nowhere, None, ("Soup", 100, "EUR", [], []))
        conn.execute("INSERT INTO restaurant_sources VALUES ('overture', 'o1', %s)", [ready])
        conn.execute("INSERT INTO restaurant_sources VALUES ('google', 'g1', %s)", [new])

    for path in MIGRATIONS.glob("000[2-6].*.sql"):
        shutil.copy(path, tmp_path)
    migrate(empty, tmp_path)
    with psycopg.connect(empty) as conn:
        conn.execute(
            "UPDATE restaurants SET state = 'deleted', state_reason = 'not_listed', checked_at = NULL WHERE id = %s",
            [closed],
        )
        conn.execute("UPDATE restaurants SET state = 'checking' WHERE id = %s", [running])

    migrate(empty, MIGRATIONS)
    with psycopg.connect(empty) as conn:
        assert conn.execute("SELECT name FROM cities WHERE state = 'active'").fetchall() == [("Valencia",)]
    pool = open_pool(empty)
    try:
        restaurants = Restaurants(pool)
        summaries = restaurants.summaries()
        loaded = {one.id: restaurants.get(one.id) for one in summaries}
        assert Listings(pool).known("overture").keys() == {"o1"}
    finally:
        pool.close()
    assert {key: one.last_check for key, one in loaded.items()} == {
        new: None,
        closed: None,
        running: None,
        no_website: None,
        no_page: None,
        no_menu: Failed(AT, Reason.NO_MENU, finder_version=2),
        blocked: Failed(AT, Reason.BLOCKED, finder_version=2),
        down: Failed(AT, Reason.UNREACHABLE, 1, 2),
        no_domain: Failed(AT, Reason.NO_DOMAIN, 1, 2),
        stuck: Failed(AT, Reason.ERROR, finder_version=1),
        gone: Failed(AT, Reason.NO_DOMAIN, 1, 1),
        empty_menu: Failed(AT, Reason.ERROR, finder_version=1),
        ready: Found(AT, 2),
    }
    assert {one.id for one in summaries if one.state is State.DELETED} == {closed}
    [menu] = loaded[ready].menus
    assert (menu.page_hash, menu.language, menu.reader_version) == ("h1", "es", 2)
    cake, gold = menu.dishes
    assert (cake.price, cake.diets) == (None, {Diet.LACTOSE_FREE})
    assert (gold.price, gold.diets) == (None, {Diet.VEGAN})
    assert loaded[ready].pages_without_menu == {"abc"}
