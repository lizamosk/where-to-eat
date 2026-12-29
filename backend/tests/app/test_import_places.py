from dataclasses import astuple

import pytest

from tests.fakes import FOOD, SITE
from where_to_eat.application.import_places import CityNotSupported


def rows(world):
    query = "SELECT name, website, state FROM restaurants ORDER BY name, website"
    return [tuple(row.values()) for row in world.sql(query)]


def test_import(world):
    known = world.add_with_menu("Known", "Soup", website=None)
    places = [
        ("Known", 39.4001, ["https://facebook.com/k", "https://known.example/#menu"]),
        ("Yummy Ramen", 39.41, ["", "https://yummy.example/?id=1"]),
        ("Yummy  ramen", 39.41, ["https://other.example/"]),  # Overture has some places twice
        ("Closed", 39.42, [], "restaurant", "Valencia", "permanently_closed"),
    ]
    assert astuple(world.import_places(*places)) == (1, 2, 0, 1, 0)
    assert rows(world) == [
        ("Known", "https://known.example/", "ready"),
        ("Yummy Ramen", "https://yummy.example/?id=1", "new"),
    ]
    assert world.dishes(known) == ["Soup"]
    before = world.sql("SELECT * FROM restaurants ORDER BY id")
    assert astuple(world.import_places(*places)) == (0, 0, 3, 0, 0)
    assert world.sql("SELECT * FROM restaurants ORDER BY id") == before

    world.import_places(("Known, a new name", 39.4001, ["https://moved.example/"]))
    assert rows(world)[0] == ("Known", "https://moved.example/", "ready")  # the same ID: the same restaurant


def test_old_restaurants_get_their_kind(world):
    """The database before the domain model did not know it, so nothing new was read."""
    world.web.pages = {"/": FOOD}
    world.import_places(("Cafe", 39.4, [SITE]))
    world.sql("UPDATE listings SET kinds = NULL")
    assert world.read_menus() == ([], {})
    assert world.import_places(("Cafe", 39.4, [SITE])).known == 1
    assert world.read_menus()[0] == ["Cafe: 5 dishes"]


def test_places_that_are_gone_are_removed(world):
    world.import_places(("Stays", 39.40), ("Gone", 39.41), ("Read", 39.42, [f"{SITE}/read"]))
    world.read_menus()
    world.add("In Rome", city="Rome", at=(41.9, 12.5))
    assert world.import_places(("Stays", 39.40)).removed == 1
    assert [name for name, *_ in rows(world)] == ["In Rome", "Read", "Stays"]


def test_several_sources(world):
    first, second, both = ("First", 39.40), ("Second", 39.41), ("Both", 39.42)
    world.import_places(first, both)
    assert astuple(world.import_places(second, both, source="other")) == (1, 1, 0, 0, 0)
    assert [name for name, *_ in rows(world)] == ["Both", "First", "Second"]
    assert world.import_places(first).removed == 0  # "Both" is still in the other source
    assert world.import_places(second, source="other").removed == 1
    assert [name for name, *_ in rows(world)] == ["First", "Second"]


def test_our_website_wins(world):
    """The menu of the wrong website goes away, and the next import does not bring it back."""
    wrong = [f"{SITE}/wrong"]
    places = [("Fuji", 39.4, wrong), ("Fuji", 39.4, wrong), ("Other", 39.5, wrong)]
    world.import_places(*places)
    world.web.pages = {"/wrong": FOOD, "/right": "<p>Ramen 12,00</p><p>Gyoza 6,50</p>"}
    world.read_menus()
    fuji = world.named("Fuji")
    assert len(world.dishes(fuji)) == 5
    for _ in range(2):
        world.import_places(*places, corrections={"o2": None})
        assert (world.get(fuji).website, world.state(fuji), world.dishes(fuji)) == (None, "new", [])
        assert world.read_menus() == ([], {})
    world.import_places(*places, corrections={"o2": f"{SITE}/right"})
    assert world.read_menus()[0] == ["Fuji: 2 dishes"]
    assert world.import_places(*places, corrections={"o2": f"{SITE}/right"}).new_website == 0
    assert world.dishes(fuji) == ["Ramen", "Gyoza"] and world.state(world.named("Other")) == "ready"


def test_unknown_city(world):
    world.sql("UPDATE cities SET name = 'Other' WHERE name = 'Valencia'")
    try:
        with pytest.raises(CityNotSupported, match="Valencia is not in the cities table"):
            world.import_places(("Known", 39.4))
        assert rows(world) == []
    finally:
        world.sql("UPDATE cities SET name = 'Valencia' WHERE name = 'Other'")
