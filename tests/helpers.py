"""Shared by the tests: saved restaurants, and waiting for the background threads."""

import json
import sqlite3
import threading
import time

import db
import menus
import overture
import restaurants
import states


def finish():
    """Wait for the background searches."""
    while threads := [t for t in threading.enumerate() if t.name.startswith(("search ", "place "))]:
        threads[0].join(5)
        assert not threads[0].is_alive()


def until(condition):
    deadline = time.monotonic() + 5
    while not (result := condition()):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    return result


def city(name="Valencia"):
    return restaurants.find_city(name)


def add_restaurant(google_id, name=None, lat=None, lng=None, website=None, where="Valencia"):
    """As if it came from Overture, and Google's ID is known. No check for menus yet."""
    [row] = db.sql(
        "INSERT INTO restaurants (city_id, name, lat, lng, website, state) VALUES (%s, %s, %s, %s, %s, %s) RETURNING *",
        city(where)["id"],
        name or f"Cafe {google_id}",
        lat,
        lng,
        website,
        states.first(website),
    )
    db.sql("INSERT INTO restaurant_sources VALUES ('google', %s, %s)", google_id, row["id"])
    return row


def restaurant(google_id):
    rows = db.sql(
        "SELECT r.* FROM restaurants r JOIN restaurant_sources s ON s.restaurant_id = r.id "
        "WHERE source = 'google' AND source_id = %s",
        google_id,
    )
    return rows[0] if rows else None


def save_menu(google_id, *dishes, name=None, url="https://saved.example/carta", version=menus.MENU_VERSION):
    """A restaurant with a menu that was read just now. A dish is its name, or a dict."""
    row = restaurant(google_id) or add_restaurant(google_id, name)
    blank = {"ingredients": [], "price": None, "currency": None}
    rows = [{"name": dish} if isinstance(dish, str) else dish for dish in dishes]
    rows = [blank | {"name_original": dish["name"]} | dish for dish in rows]
    menu = {"url": url, "hash": "old", "found_by": "website", "version": version, "dishes": rows}
    row = states.move("restaurants", row, "checking", checked_at=states.NOW)
    with db.pool().connection() as conn:
        menus.save_menus(conn, row["id"], [menu])
        return states.move("restaurants", row, "ready", conn)


def load(google_id):
    return menus.load(restaurant(google_id))


def place(google_id, **more):
    """What a search knows about a place of Google."""
    known = {"google_id": google_id, "name": f"Cafe {google_id}", "city": city(), "location": None}
    return known | {"restaurant": restaurant(google_id)} | more


def check(google_id, source=menus.from_website, **more):
    return menus.update(place(google_id, **more), source)


def long_ago(google_id):
    db.sql("UPDATE restaurants SET checked_at = '2020-01-01' WHERE id = %s", restaurant(google_id)["id"])


def set_version(google_id, version):
    db.sql(
        "UPDATE menus SET attributes = attributes || jsonb_build_object('version', %s::int) WHERE restaurant_id = %s",
        version,
        restaurant(google_id)["id"],
    )


def overture_file(*rows):
    """(name, lat, lng) or (name, lat, lng, websites, status, type, town), the ID is "o1", "o2"..."""
    defaults = ["[]", None, "restaurant", "Valencia"]
    overture.FILE.unlink(missing_ok=True)
    with sqlite3.connect(overture.FILE) as conn:
        conn.execute("CREATE TABLE places (id, name, city, address, lat, lng, websites, status, hierarchy)")
        for number, (name, lat, lng, *more) in enumerate(rows, 1):
            websites, status, kind, town = more + defaults[len(more) :]
            address = json.dumps({"street": "Overture street", "postcode": "46001", "city": town, "country": "ES"})
            types = json.dumps(["food_and_drink", kind])
            values = (f"o{number}", name, "Valencia", address, lat, lng, websites, status, types)
            conn.execute("INSERT INTO places VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
