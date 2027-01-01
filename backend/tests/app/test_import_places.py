from dataclasses import astuple

import pytest

from tests.fakes import FOOD, SITE
from where_to_eat.application.import_places import MAX_PLACES, CityNotSupported, TooManyPlaces
from where_to_eat.domain.geography import Address
from where_to_eat.domain.listing import SEARCH_AGAIN_AFTER
from where_to_eat.domain.restaurant import TooManyDeleted

CLOSED = ("Closed", 39.42, [], "restaurant", "Valencia", "permanently_closed")


def rows(world):
    query = "SELECT name, website, state FROM restaurants ORDER BY name, website"
    return [tuple(row.values()) for row in world.sql(query)]


def test_import(world):
    known = world.add_with_menu("Known", "Soup", website=None)
    places = [
        ("Known", 39.4001, ["https://facebook.com/k", "https://known.example/#menu"]),
        ("Yummy Ramen", 39.41, ["", "https://yummy.example/?id=1"]),
        ("Yummy  ramen", 39.41, ["https://other.example/"]),  # Overture has some places twice
        CLOSED,
    ]
    assert astuple(world.import_places(*places)) == (1, 2, 0, 1, 0)
    assert rows(world) == [
        ("Known", "https://known.example/", "active"),
        ("Yummy Ramen", "https://yummy.example/?id=1", "active"),
    ]
    assert world.dishes(known) == ["Soup"]
    before = world.sql("SELECT * FROM restaurants ORDER BY id")
    assert astuple(world.import_places(*places)) == (0, 0, 3, 0, 0)
    assert world.sql("SELECT * FROM restaurants ORDER BY id") == before

    world.import_places(("Known, a new name", 39.4001, ["https://moved.example/"]))
    assert rows(world)[0] == ("Known", "https://moved.example/", "active")  # the same ID: the same restaurant


def test_a_website_that_comes_later(world):
    world.web.pages = {"/": FOOD}
    for _ in range(2):
        world.import_places(("Cafe", 39.4))
        assert world.read_menus() == ([], {})
    world.import_places(("Cafe", 39.4, [SITE]))
    assert world.read_menus()[0] == ["Cafe: 5 dishes"]


def test_website_from_an_email(world):
    emails = ["info@hostalet.example"]
    world.import_places(
        ("El Hostalet", 39.4, [], "alcoholic_beverage_venue", "Valencia", None, emails),
        ("Hostalet", 39.41, [SITE], "restaurant", "Valencia", None, emails),
    )
    assert rows(world) == [("El Hostalet", "http://hostalet.example/", "active"), ("Hostalet", SITE, "active")]


def test_places_that_are_gone_are_deleted(world):
    def found():
        answer = world.discover()
        return [place["name"] for place in answer["places"] + answer["maybe"]]

    stay = [("Soup Stays", 39.40), ("Other", 39.43)]
    gone = [("Soup Gone", 39.41), ("Read", 39.42, [f"{SITE}/read"])]
    world.web.pages = {"/read": "<p>Soup 5,50</p>"}
    world.import_places(*stay, *gone)
    world.read_menus()
    world.add("In Rome", city="Rome", at=(41.9, 12.5), website=None)
    assert found() == ["Read", "Soup Gone", "Soup Stays"]

    assert world.import_places(*stay).deleted == 2
    read = world.named("Read")
    assert (world.checked(read), world.dishes(read)) == ("found", ["Soup"])
    assert found() == ["Soup Stays"]
    assert world.import_places(*stay).deleted == 0
    world.clock.later(days=100)
    assert world.read_menus() == ([], {})

    assert astuple(world.import_places(*stay, *gone)) == (0, 2, 2, 0, 0)
    assert found() == ["Read", "Soup Gone", "Soup Stays"]
    asked = len(world.ai.menus)
    assert world.read_menus() == (["Read: 1 dishes"], {"unchanged": 1})  # its last check is 100 days old
    assert len(world.ai.menus) == asked


def test_only_cities_with_restaurants_are_shown(world):
    def shown():
        world.import_places(("Cafe", 39.4))
        return [city["name"] for city in world.api.get("/cities").json()]

    assert shown() == ["Valencia"]
    rome = world.add("In Rome", city="Rome", at=(41.9, 12.5))
    assert shown() == ["Rome", "Valencia"]
    world.sql("DELETE FROM listings WHERE restaurant_id = %s", rome)
    assert shown() == ["Valencia"]
    world.add("New in Rome", city="Rome", at=(41.95, 12.5))
    assert shown() == ["Rome", "Valencia"]


def test_a_restaurant_with_another_id_is_not_deleted(world):
    world.import_places(("Cafe", 39.4), ("Other", 39.5))
    assert astuple(world.import_places(CLOSED, ("Other", 39.5), ("Cafe", 39.4))) == (0, 1, 1, 0, 0)
    assert rows(world) == [("Cafe", None, "active"), ("Other", None, "active")]


def test_deleted_while_it_was_read(world):
    """The AI is paid, so its answer is kept for the day when the restaurant is listed again."""
    world.import_places(("Stays", 39.40), ("Gone", 39.41, [SITE]))
    read = world.ai.read_lines

    def delete_then_read(parts):
        assert world.import_places(("Stays", 39.40)).deleted == 1
        return read(parts)

    world.web.pages = {"/": FOOD}
    world.ai.read_menu = delete_then_read
    assert world.read_menus() == (["Gone: 5 dishes"], {"read": 1})
    assert [name for name, _, state in rows(world) if state == "deleted"] == ["Gone"]


def test_an_import_that_would_delete_most_restaurants_changes_nothing(world):
    world.import_places(("A", 39.40), ("B", 39.41), ("C", 39.42))
    tables = ("SELECT * FROM restaurants ORDER BY id", "SELECT * FROM listings ORDER BY source_id")
    before = [world.sql(table) for table in tables]
    for places in ([("A", 39.40), CLOSED, CLOSED, ("New", 39.45)], []):
        with pytest.raises(TooManyDeleted):
            world.import_places(*places)
        assert [world.sql(table) for table in tables] == before


def test_places_outside_the_city_are_left_out(world):
    world.import_places(("Inside", 39.4), ("Outside", 40.1))
    assert [name for name, *_ in rows(world)] == ["Inside"]


def test_a_too_large_source_is_refused(world):
    small_bar = ("Bar", 39.4, [], "alcoholic_beverage_venue")
    with pytest.raises(TooManyPlaces, match="overture has more than 100000 places"):
        world.import_places(*[small_bar] * (MAX_PLACES + 1))
    assert rows(world) == []


def test_several_sources(world):
    first, second, both = ("First", 39.40), ("Second", 39.41), ("Both", 39.42)
    world.import_places(first, both)
    assert astuple(world.import_places(second, both, source="other")) == (1, 1, 0, 0, 0)
    assert [name for name, *_ in rows(world)] == ["Both", "First", "Second"]
    assert world.import_places(first).deleted == 0  # "Both" is still in the other source
    assert world.import_places(second, source="other").deleted == 1
    assert [(name, state) for name, _, state in rows(world)] == [
        ("Both", "deleted"),
        ("First", "active"),
        ("Second", "active"),
    ]


def test_a_wrong_website(world):
    """Its menu goes away, and the next import does not bring it back. It is right again when the source has another."""
    wrong = f"{SITE}/wrong"
    places = [("Fuji", 39.4, [wrong]), ("Fuji", 39.4, [wrong]), ("Other", 39.5, [wrong])]
    world.import_places(*places)
    world.web.pages = {"/wrong": FOOD, "/right": "<p>Ramen 12,00</p><p>Gyoza 6,50</p>"}
    world.read_menus()
    fuji = world.named("Fuji")
    assert len(world.dishes(fuji)) == 5
    for _ in range(2):
        world.import_places(*places, wrong={"o2": wrong})
        assert (world.get(fuji).website, world.checked(fuji), world.dishes(fuji)) == (None, None, [])
        assert world.read_menus() == ([], {})
    places[1] = ("Fuji", 39.4, [f"{SITE}/right"])
    world.import_places(*places, wrong={"o2": wrong})
    assert world.read_menus()[0] == ["Fuji: 2 dishes"]
    assert world.import_places(*places, wrong={"o2": wrong}).new_website == 0
    assert world.dishes(fuji) == ["Ramen", "Gyoza"] and world.checked(world.named("Other")) == "found"


def test_places_that_we_leave_out(world):
    """The import hides a place that it has added before, and brings it back without the correction."""
    places = [("Open", 39.4, [SITE]), ("Not a restaurant", 39.5, [SITE]), ("Another", 39.6, [SITE])]
    world.import_places(*places)
    for deleted in (1, 0):
        assert world.import_places(*places, wrong={"o2": None}).deleted == deleted
        assert [(name, state) for name, _, state in rows(world)] == [
            ("Another", "active"),
            ("Not a restaurant", "deleted"),
            ("Open", "active"),
        ]
    world.import_places(*places)
    assert {state for _, _, state in rows(world)} == {"active"}


def test_a_restaurant_that_overture_does_not_have(world):
    """When Overture gets it too, it stays one restaurant, and its website does not change every day."""
    with world.missing.open("a") as lines:
        lines.write(f"z-gigi,Gigi,39.41,-0.3,Our street 41,46002,{SITE}/ours,\n")
    world.web.pages = {"/ours": FOOD}
    assert astuple(world.import_places(("Cafe", 39.4))) == (2, 0, 0, 0, 0)
    assert world.read_menus()[0] == ["Gigi: 5 dishes"]
    gigi = world.named("Gigi")
    assert world.get(gigi).address == Address("Our street 41", "46002", "Valencia", "ES")
    assert astuple(world.import_places(("Cafe", 39.4))) == (0, 0, 2, 0, 0)

    both = [("Cafe", 39.4), ("Gigi", 39.41, [f"{SITE}/theirs"])]
    assert astuple(world.import_places(*both)) == (0, 1, 2, 1, 0)
    assert astuple(world.import_places(*both)) == (0, 0, 3, 0, 0)
    assert rows(world) == [("Cafe", None, "active"), ("Gigi", f"{SITE}/theirs", "active")]
    assert world.named("Gigi") == gigi


def import_for_a_month(world, *places, wrong=None):
    """Every restaurant without a website has its day in it."""
    for _ in range(SEARCH_AGAIN_AFTER):
        world.clock.later(days=1)
        world.import_places(*places, wrong=wrong)


def test_a_website_that_we_find(world):
    def place(name, lat, kind="restaurant", websites=(), phone="+34960812357"):
        return (name, lat, list(websites), kind, "Valencia", None, None, [phone])

    contact = "<a href='/contacto'>Contacto</a>"
    world.web.pages = {
        "http://barsol.es/": "->https://www.barsol.es/es",
        "https://www.barsol.es/es": contact,
        "https://www.barsol.es/contacto": "Tel. 960-81 23.57",
        "http://luna.com/": f"{contact} Tel. 960 000 000",  # of another Luna
        "http://ramen.com/": "->https://facebook.com/ramen",
        "https://facebook.com/ramen": "960812357",
        "http://casino.com/": "960812357 domain is for sale",
        "http://broken.com/": RuntimeError("our mistake"),
        "http://dead.com/": "960812357",
    }
    dead = "https://dead.example/"
    places = [
        place("Bar Sol", 39.40, "alcoholic_beverage_venue"),
        place("Luna", 39.41),
        place("Ramen", 39.42),
        place("Casino", 39.43),
        place("Broken", 39.44),
        place("Dead", 39.45, websites=[dead]),
        place("No phone", 39.46, phone="112"),
    ]
    import_for_a_month(world, *places, wrong={"o6": dead})
    found = [
        ("Bar Sol", "https://www.barsol.es/es", "active"),
        ("Broken", None, "active"),
        ("Casino", None, "active"),
        ("Dead", "http://dead.com/", "active"),
        ("Luna", None, "active"),
        ("No phone", None, "active"),
        ("Ramen", None, "active"),
    ]
    assert rows(world) == found

    world.web.pages = {}  # what we have found stays, and is not searched again
    import_for_a_month(world, *places, wrong={"o6": dead})
    assert rows(world) == found
    places[0] = place("Bar Sol", 39.40, "alcoholic_beverage_venue", ["https://sol.example/"])
    world.import_places(*places, wrong={"o6": dead})
    assert rows(world)[0] == ("Bar Sol", "https://sol.example/", "active")  # the source knows better


def test_unknown_city(world):
    world.sql("UPDATE cities SET name = 'Other' WHERE name = 'Valencia'")
    try:
        with pytest.raises(CityNotSupported, match="Valencia is not in the cities table"):
            world.import_places(("Known", 39.4))
        assert rows(world) == []
    finally:
        world.sql("UPDATE cities SET name = 'Valencia' WHERE name = 'Other'")
