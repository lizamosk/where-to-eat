"""Clean data: no duplicates, nothing messy, and the import from Overture."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import get_args

import httpx
import psycopg
import pytest
from psycopg.types.json import Jsonb
from werkzeug.serving import make_server

import app as main
import db
import menus
import overture
import restaurants
from helpers import add_restaurant, city, load, overture_file, restaurant, save_menu
from test_app import world  # noqa: F401

NEW = "INSERT INTO restaurants (city_id, name, lat, lng) VALUES (%s, %s, %s, %s)"


@pytest.mark.parametrize(
    ("name", "lat", "refused"),
    [
        ("Yummy Ramen", 39.4702, True),  # 20 meters
        ("YÚMMY  ramen!", 39.4702, True),
        ("Yummy Ramen", 39.4715, False),  # 170 meters: two branches of Saona are that close
        ("Yummy Ramen Bar", 39.4702, False),
    ],
)
def test_duplicates(name, lat, refused):
    db.sql(NEW, city()["id"], "Yummy Ramen", 39.47, -0.37)
    if refused:
        with pytest.raises(psycopg.errors.ExclusionViolation):
            db.sql(NEW, city()["id"], name, lat, -0.37)
    else:
        db.sql(NEW, city()["id"], name, lat, -0.37)
    db.sql(NEW, city("Rome")["id"], name, lat, -0.37)  # another city


def test_name_key_is_the_same_in_python():
    for name in ("Café Dalí", "L'Hort Al Nu", "O´Peregrino", "Борщ", "ラーメン", "Straße 7", "Bar & Co."):
        [row] = db.sql(NEW + " RETURNING name_key", city()["id"], name, None, None)
        assert row["name_key"] == overture.letters(name)


DISH = "INSERT INTO dishes (menu_id, name, name_original, {}) SELECT id, 'a', 'a', %s FROM menus"


@pytest.mark.parametrize(
    ("query", "value"),
    [
        ("UPDATE restaurants SET name = %s", "  "),
        ("UPDATE restaurants SET lng = -0.3, lat = %s", 394),
        ("UPDATE restaurants SET lat = %s", 39.4),  # without lng
        ("UPDATE restaurants SET website = %s", "ftp://a.example"),
        ("UPDATE restaurants SET state = %s", "readed"),
        ("UPDATE restaurants SET state = %s", "new"),  # but it was checked
        ("UPDATE restaurants SET state = %s", "no_website"),  # the same
        ("UPDATE restaurants SET address = %s", Jsonb("a street")),
        ("UPDATE restaurant_sources SET source = %s", "gogle"),
        ("UPDATE menus SET url = %s", "menu.pdf"),
        ("UPDATE cities SET country = %s", "Spain"),
        ("UPDATE dishes SET name = %s", ""),
        ("UPDATE dishes SET name_original = %s", " "),
        (DISH.format("price_cents"), 100),  # without a currency
        (DISH.format("currency"), "€"),
        (DISH.format("allergens"), Jsonb(["dairy"])),
        (DISH.format("allergens"), Jsonb("milk")),
        (DISH.format("diets"), Jsonb(["keto"])),
        (DISH.format("ingredients"), Jsonb({"a": 1})),
        ("UPDATE dishes SET currency = 'EUR', price_cents = %s", -1),
    ],
)
def test_tables_refuse_messy_data(query, value):
    save_menu("A", "Soup")
    with pytest.raises(psycopg.errors.CheckViolation):
        db.sql(query, value)


def test_every_allergen_and_diet_of_the_ai_fits():
    save_menu("A", {"name": "x", "allergens": get_args(menus.Allergen), "diets": get_args(menus.Diet)})
    assert len(load("A")["dishes"][0]["allergens"]) == 14


def test_messy_menu_is_cleaned():
    """What the AI can answer, and the tables would refuse."""
    dishes = [
        {"name": " Soup\0 ", "name_original": "", "price": 5, "currency": "€", "ingredients": ["", " leek "]},
        {"name": "Bread", "price": 2, "currency": None},  # the currency of the others
        {"name": "Fish", "price": 9, "currency": "euros"},
        {"name": " ", "price": 1, "currency": "EUR"},
    ]
    save_menu("A", *dishes)
    saved = [tuple(dish.values())[:5] for dish in load("A")["dishes"]]
    assert saved == [
        ("Soup", "Soup", ["leek"], 5, "EUR"),
        ("Bread", "Bread", [], 2, "EUR"),
        ("Fish", "Fish", [], 9, "EUR"),
    ]
    save_menu("A", {"name": "Soup", "price": 5, "currency": None})
    assert load("A")["dishes"][0]["price"] is None  # 5 of what?


def rows():
    query = "SELECT name, website, state FROM restaurants ORDER BY name, website"
    return [tuple(row.values()) for row in db.sql(query)]


def test_import_overture():
    save_menu("G", "Soup", name="Known")
    db.sql("UPDATE restaurants SET lat = 39.4, lng = -0.3")
    overture_file(
        ("Known", 39.4001, -0.3, '["https://facebook.com/k", "https://known.example/#menu"]'),
        ("Yummy Ramen", 39.41, -0.3, '["", "https://yummy.example/?id=1"]'),
        ("Yummy  ramen", 39.41, -0.3, '["https://other.example/"]'),  # Overture has some places twice
        ("Closed", 39.42, -0.3, "[]", "permanently_closed"),
    )
    first = restaurants.import_overture()
    assert (first["new"], first["merged"], first["new website"]) == (1, 2, 1)
    expected = [("Known", "https://known.example/", "ready"), ("Yummy Ramen", "https://yummy.example/?id=1", "new")]
    assert rows() == expected and len(load("G")["dishes"]) == 1
    assert [row["n"] for row in db.sql("SELECT count(*) AS n FROM restaurant_sources WHERE source = 'overture'")] == [3]

    before = db.sql("SELECT * FROM restaurants ORDER BY id")
    again = restaurants.import_overture()
    assert dict(+again) == {"known": 3} and db.sql("SELECT * FROM restaurants ORDER BY id") == before

    overture_file(("Known, a new name", 39.4001, -0.3, '["https://moved.example/"]'))
    assert restaurants.import_overture()["new website"] == 1  # the same ID: still the same restaurant
    assert rows()[0] == ("Known", "https://moved.example/", "ready")


def test_import_and_places_without_a_website(monkeypatch, tmp_path):
    overture_file(("Later", 39.4, -0.3), ("Closed", 39.41, -0.3))
    restaurants.import_overture()
    assert rows() == [("Closed", None, "no_website"), ("Later", None, "no_website")]

    site = "https://later.example/"
    overture_file(("Later", 39.4, -0.3, f'["{site}"]'))
    assert restaurants.import_overture()["removed"] == 1
    assert rows() == [("Later", site, "new")]

    ours = tmp_path / "websites.csv"
    monkeypatch.setattr(overture, "WEBSITES", ours)
    removed = "overture_id,website,note\no1,,not theirs\n"
    ours.write_text(removed)
    restaurants.import_overture()
    assert rows() == [("Later", None, "no_website")]

    ours.write_text("overture_id,website,note\n")
    restaurants.import_overture()
    db.sql("UPDATE restaurants SET state = 'ready', checked_at = now()")
    ours.write_text(removed)
    restaurants.import_overture()
    [row] = db.sql("SELECT website, state, checked_at FROM restaurants")
    assert row == {"website": None, "state": "no_website", "checked_at": None}


def test_merge_gives_a_website():
    add_restaurant("G", "Via Dolce")
    overture_file(("Via Dolce Cannoleria", 39.4, -0.3, '["https://dolce.example/"]'))
    restaurants.import_overture()
    assert restaurants.link("G", "Via Dolce", city()["id"], HERE)["state"] == "new"
    assert rows() == [("Via Dolce", "https://dolce.example/", "new")]


def test_import_does_not_disturb_a_running_check():
    row = main.menus.start(add_restaurant("G", "Known", 39.4, -0.3))
    overture_file(("Known", 39.4, -0.3, '["https://known.example/"]'))
    restaurants.import_overture()
    assert restaurant("G") == row  # its website waits for the next import


def test_import_of_an_unknown_city():
    overture_file(("Known", 39.4, -0.3))
    db.sql("UPDATE cities SET name = 'Other' WHERE name = 'Valencia'")
    try:
        with pytest.raises(ValueError, match="Valencia is not in the cities table"):
            restaurants.import_overture()
        assert rows() == []
    finally:
        db.sql("UPDATE cities SET name = 'Valencia' WHERE name = 'Other'")


def test_google_place_finds_our_restaurant():
    add_restaurant("other", "Latte e Farina", 39.4, -0.3)
    db.sql("DELETE FROM restaurant_sources")
    here, far = {"latitude": 39.401, "longitude": -0.3}, {"latitude": 39.41, "longitude": -0.3}
    valencia = city()["id"]
    assert restaurants.link("1", "Latte e Farina", valencia, far) is None
    assert restaurants.link("1", "Latte", valencia, here)["name"] == "Latte e Farina"
    assert restaurants.link("2", "Bar", valencia, here) is None  # too short to be sure
    assert restaurants.link("3", "Latte e Farina", city("Rome")["id"], here) is None
    assert restaurants.link("1", "Renamed", valencia, far)["name"] == "Latte e Farina"  # now by its ID
    assert restaurant("1") and not restaurant("2")


HERE = {"latitude": 39.401, "longitude": -0.3}


def two_rows():
    """Google's has a menu, Overture's has the coordinates and the website."""
    save_menu("G", "Soup", name="Via Dolce")
    overture_file(("Via Dolce Cannoleria", 39.4, -0.3, '["https://dolce.example/"]'))
    restaurants.import_overture()
    assert len(rows()) == 2


def test_google_shows_that_two_are_one():
    two_rows()
    before = restaurant("G")
    far = {"latitude": 39.41, "longitude": -0.3}
    assert restaurants.link("G", "Via Dolce", city()["id"], far) == before and len(rows()) == 2
    assert restaurants.link("G", "Via Dolce", city()["id"], None) == before and len(rows()) == 2
    assert restaurants.link("G", "Other name", city()["id"], HERE)["id"] == before["id"]  # our own name fits
    assert rows() == [("Via Dolce", "https://dolce.example/", "ready")] and len(load("G")["dishes"]) == 1
    merged = restaurant("G")
    assert (merged["lat"], merged["address"]["street"]) == (39.4, "Overture street")  # Overture's, not Google's
    assert restaurants.known_as("overture", "o1") == merged
    assert restaurants.import_overture()["known"] == 1 and len(rows()) == 1  # it does not come back


def test_merge_keeps_the_menu_of_the_located_one():
    two_rows()
    db.sql(
        "INSERT INTO restaurant_sources SELECT 'google', 'G2', restaurant_id FROM restaurant_sources WHERE source = 'overture'"
    )
    save_menu("G2", "Cannoli", "Coffee")
    assert restaurants.link("G", "Via Dolce", city()["id"], HERE)["name"] == "Via Dolce Cannoleria"
    assert len(rows()) == 1 and [dish["name"] for dish in load("G")["dishes"]] == ["Cannoli", "Coffee"]


def test_merge_waits_for_a_running_check():
    two_rows()
    located = restaurants.known_as("overture", "o1")
    menus.start(located)
    assert restaurants.link("G", "Via Dolce", city()["id"], HERE)["lat"] is None and len(rows()) == 2


def test_merge_refused_by_a_third_one():
    two_rows()
    db.sql(NEW, city()["id"], "Via Dolce", 39.4001, -0.3)
    located = restaurants.known_as("overture", "o1")
    with pytest.raises(psycopg.errors.ExclusionViolation):
        restaurants.merge(restaurant("G"), located)
    assert len(rows()) == 3 and load("G")["dishes"]  # nothing is lost


def test_merge_many_at_once():
    two_rows()
    together = threading.Barrier(4)

    def link(_):
        together.wait(5)
        return restaurants.link("G", "Via Dolce", city()["id"], HERE)["id"]

    with ThreadPoolExecutor(4) as pool:
        assert set(pool.map(link, range(4))) == {restaurant("G")["id"]}
    assert len(rows()) == 1 and restaurant("G")["lat"] == 39.4


def test_merge_command():
    two_rows()
    run = main.app.test_cli_runner().invoke
    assert run(args=["merge", "G", "nope"]).exit_code == 1
    assert run(args=["merge", "G", "o1"]).output == "Via Dolce + Via Dolce Cannoleria: one restaurant now\n"
    assert run(args=["merge", "G", "o1"]).output == "Already one restaurant\n"
    assert len(rows()) == 1


def test_all_together_over_http(world):  # noqa: F811
    """Import, search, wait, search again: as the website does it, through a real server."""
    db.sql("DELETE FROM restaurants")
    overture_file(("Cafe A", 39.4, -0.3, '["https://a.example/"]'), ("Chicken House", 39.45, -0.3))
    output = main.app.test_cli_runner().invoke(args=["import-overture"]).output
    assert output == "2 new, 0 merged, 0 known, 0 new website, 0 removed\n"

    server = make_server("127.0.0.1", 0, main.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{server.port}") as client:
            assert "Valencia" in [found["name"] for found in client.get("/cities").json()]
            body = {"city": "Valencia", "dish": "chicken salad"}
            response = client.post("/discover", json=body)
            assert response.status_code == 202
            answer = response.json()
            deadline = time.monotonic() + 10
            while answer["state"] == "searching" and time.monotonic() < deadline:
                time.sleep(0.05)
                answer = client.get(f"/discover/{answer['id']}").json()
            assert answer["state"] == "done"
            [cafe] = [found for found in answer["places"] if found["name"] == "Cafe A"]
            assert cafe["address"] == "Overture street, Valencia" and cafe["dishes"][0]["name"] == "Chicken salad"
            assert [found["name"] for found in answer["maybe"]] == ["Chicken House"]
            again = client.post("/discover", json=body)
            assert (again.status_code, again.json()) == (200, answer) and world.searches == 1
    finally:
        server.shutdown()
    assert restaurant("A")["state"] == "ready"
    assert "Cafe low" not in [row["name"] for row in db.sql("SELECT name FROM restaurants")]


def test_no_real_connections():
    with pytest.raises(AssertionError, match="A test looked for"):
        httpx.get("https://example.com")
