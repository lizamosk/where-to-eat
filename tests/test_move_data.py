"""flask move-data: from the tables of December 2026."""

import os
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

import app as main
import db

TRIED = "2026-12-20T10:00:00+00:00"


@pytest.fixture
def old_database(postgres, monkeypatch):
    """Another database in the same Postgres, with the old tables."""
    with psycopg.connect(postgres, autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS old_data")
        conn.execute("CREATE DATABASE old_data")
    address = make_conninfo(postgres, dbname="old_data")
    monkeypatch.setitem(os.environ, "DATABASE_URL", address)
    monkeypatch.setattr(db, "connections", None)
    db.sql(Path(__file__).with_name("old_schema.sql").read_text())
    yield
    db.connections.close()


def add_old(google_id, name, dishes=(), tried=TRIED, lat=None, city="valencia"):
    attributes = {"tried_at": tried, "web_searched": True} if tried else {}
    if dishes:
        attributes |= {"menu_url": f"https://{google_id}.example/", "menu_hash": f"hash {google_id}", "menu_version": 1}
        attributes |= {"found_by": "website"}
    [row] = db.sql(
        "INSERT INTO restaurants (google_id, name, city, lat, lng, attributes) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        google_id,
        name,
        city,
        lat,
        lat and -0.3,
        Jsonb(attributes),
    )
    for dish in dishes:
        db.sql(
            "INSERT INTO dishes (restaurant_id, name, name_original, price_cents, currency, allergens) "
            "VALUES (%s, %s, %s, 950, 'EUR', '[\"milk\"]')",
            row["id"],
            *dish,
        )


def test_move_data(old_database):
    add_old("menu", "Cafè A", [("Soup", "Sopa"), ("Bread", "")], lat=39.4)
    add_old("twin", "Cafè A", lat=39.4)  # the same place under two IDs of Google
    add_old("none", "No menu", city="london")
    add_old("new", "Not tried", tried=None)
    add_old("noname", None, [("Tub", "Tub")])
    db.sql("INSERT INTO usage (month, lookups, ai_usd) VALUES ('2026-12', 7, 1.5)")
    result = main.app.test_cli_runner().invoke(args=["move-data"])
    assert result.exception is None

    rows = db.sql(
        "SELECT r.name, c.name AS city, state, checked_at IS NULL AS never, r.attributes, "
        "(SELECT array_agg(source_id ORDER BY source_id) FROM restaurant_sources WHERE restaurant_id = r.id) AS ids "
        "FROM restaurants r JOIN cities c ON c.id = city_id ORDER BY r.name"
    )
    assert [tuple(row.values()) for row in rows] == [
        ("Cafè A", "Valencia", "ready", False, {"web_searched": True}, ["menu", "twin"]),
        ("No menu", "London", "no_menu", False, {"web_searched": True}, ["none"]),
        ("Not tried", "Valencia", "no_website", True, {}, ["new"]),
    ]
    [menu] = db.sql("SELECT url, hash, attributes FROM menus")
    assert (menu["url"], menu["hash"]) == ("https://menu.example/", "hash menu")
    assert menu["attributes"] == {"found_by": "website", "version": 1}
    dishes = db.sql("SELECT name, name_original, price_cents, allergens FROM dishes ORDER BY name")
    assert [tuple(dish.values()) for dish in dishes] == [
        ("Bread", "Bread", 950, ["milk"]),  # an empty original name gets the English one
        ("Soup", "Sopa", 950, ["milk"]),
    ]
    assert db.sql("SELECT lookups, ai_usd FROM usage") == [{"lookups": 7, "ai_usd": 1.5}]
    assert db.sql("SELECT count(*) AS n FROM old.restaurants")[0]["n"] == 5  # nothing is deleted


def test_a_problem_changes_nothing(old_database):
    add_old("a", "Cafe", city="atlantis")
    assert main.app.test_cli_runner().invoke(args=["move-data"]).exception
    assert db.sql("SELECT google_id FROM restaurants") == [{"google_id": "a"}]
    assert db.sql("SELECT 1 FROM pg_namespace WHERE nspname = 'old'") == []
