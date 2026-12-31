import httpx2
import pytest

from tests.fakes import FOOD, NO_DOMAIN, SITE
from where_to_eat.adapters.postgres.restaurants import StaleRestaurant

NOTHING = ([], {})


def test_order(world):
    rows = [
        ("Good Food", 39.40, [f"{SITE}/good"]),
        ("Dead Site", 39.41, [f"{SITE}/dead"]),
        ("Small Bar", 39.42, [f"{SITE}/bar"], "alcoholic_beverage_venue"),
        ("No Site", 39.43),
    ]
    world.import_places(*rows)
    world.web.pages = {"/good": FOOD, "/bar": FOOD.replace("Sopa", "Crema")}
    assert world.read_menus(limit=1) == (["Good Food: 5 dishes"], {"read": 1})
    world.ai.broken_by = "Crema"
    lines, totals = world.read_menus()
    assert lines == [
        "Dead Site: the page of the website does not open",
        "Small Bar: error: The AI limit at OpenRouter is used",
    ]
    assert totals == {"page_missing": 1, "failed": 1}
    world.ai.broken_by = None
    world.clock.later(days=1)
    assert world.read_menus()[0] == ["Small Bar: 5 dishes"]  # the failed one again, not the dead one
    assert world.read_menus() == NOTHING


def test_ai_limit_stops_the_others(world):
    world.web.pages = {"/": FOOD}
    world.ai.broken_by = "Sopa"
    keys = [world.add(f"Cafe {i}", at=(39 + i, 0)) for i in range(3)]
    lines, totals = world.read_menus()
    assert (len(lines), totals) == (1, {"failed": 1, "not read": 2})
    assert [world.checked(key) for key in keys] == ["error", None, None]


def test_one_bad_restaurant_does_not_stop_the_others(world):
    world.web.pages = {"/bad": "<p>Bad 1,00</p>", "/good": FOOD}
    read = world.ai.read_lines
    world.ai.read_menu = lambda parts: httpx2.Response(400, json={"error": {}}) if "Bad" in parts[0] else read(parts)
    world.add("Bad", website=f"{SITE}/bad")
    world.add("Good", website=f"{SITE}/good", at=(39.5, 0))
    lines, totals = world.read_menus()
    assert lines[1] == "Good: 5 dishes" and totals == {"failed": 1, "read": 1}


def test_a_page_that_always_fails_is_paid_less_often(world):
    world.web.pages = {"/": FOOD}
    world.ai.read_menu = lambda _: httpx2.Response(400, json={"error": {}})
    world.add()
    for _ in range(32):
        world.read_menus()
        world.clock.later(days=1)
    assert len(world.ai.menus) == 6  # after 0, 1, 3, 7, 15 and 31 days


@pytest.mark.parametrize(
    ("pages", "line"),
    [
        ({"/": "<p>Bienvenidos</p>"}, "Cafe A: no menu"),
        ({"/robots.txt": "User-agent: *\nDisallow: /"}, "Cafe A: the website does not allow us"),
    ],
)
def test_places_without_a_menu_are_read_again(world, pages, line):
    """Not every time: after 90 days, or when we find menus in a better way."""
    world.web.pages = pages
    world.add()
    assert world.read_menus()[0] == [line]
    world.clock.later(days=89)
    assert world.read_menus() == NOTHING
    world.clock.later(days=1)
    assert world.read_menus()[0] == [line]
    world.sql("UPDATE menu_checks SET attributes = attributes || '{\"finder_version\": 1}'")
    assert world.read_menus()[0] == [line]
    assert world.read_menus() == NOTHING


def test_old_menus_are_read_again(world):
    world.web.pages = {"/": FOOD, "/carta": 404}
    world.add_with_menu("Old version", "Soup", at=(39.2, 0), version=0)
    world.add_with_menu("Broken", "Soup", at=(39.3, 0), version=0, website=None)
    world.clock.later(days=7)
    world.add_with_menu("Fresh", "Soup", at=(39.1, 0))
    lines = []
    for _ in range(30):
        lines += world.read_menus()[0]
        assert world.read_menus() == NOTHING
        world.clock.later(days=1)
    assert sorted(lines) == ["Broken: no menu, the old dishes stay", "Old version: 5 dishes"]
    world.clock.later(days=90)
    lines, _ = world.read_menus()
    assert sorted(line.split(":")[0] for line in lines) == ["Broken", "Fresh", "Old version"]


def test_down_websites_wait_for_the_new_ones(world):
    world.web.pages = {"/down": 503, "/next": FOOD}
    world.add("Down", website=f"{SITE}/down")
    world.add("Next", website=f"{SITE}/next", at=(39.5, 0))
    down = ["Down: the website is down"]
    assert [world.read_menus(limit=1)[0] for _ in range(3)] == [down, ["Next: 5 dishes"], []]
    world.clock.later(days=7)
    assert world.read_menus()[0] == down


def test_down_website_with_an_old_menu(world):
    world.web.pages = {"/": 503}
    world.add_with_menu("Down", "Soup")
    world.clock.later(days=90)
    assert world.read_menus() == (["Down: the website is down, the old dishes stay"], {"unreachable": 1})
    assert [place["name"] for place in world.discover()["places"]] == ["Down"]
    world.clock.later(days=6)
    assert world.read_menus() == NOTHING
    world.web.pages = {"/": FOOD}
    world.clock.later(days=1)
    assert world.read_menus()[0] == ["Down: 5 dishes"]


def test_gone_website_waits_for_a_new_one(world):
    world.import_places(("Gone", 39.4, [f"{SITE}/gone"]))
    world.web.pages = {"/gone": NO_DOMAIN, "/moved": FOOD}
    world.read_menus()
    world.clock.later(days=7)
    assert world.read_menus()[0] == ["Gone: the website has no domain"]
    assert world.read_menus() == NOTHING
    world.import_places(("Gone", 39.4, [f"{SITE}/gone"]))
    assert world.read_menus() == NOTHING
    world.import_places(("Gone", 39.4, [f"{SITE}/moved"]))
    assert world.read_menus()[0] == ["Gone: 5 dishes"]


def test_changed_while_it_was_read(world):
    """An import changes the website while the old one is read: the newer restaurant stays."""
    cafe = world.add()
    read = world.ai.read_lines

    def change_then_read(parts):
        world.import_places(("Cafe A", 39.4, [f"{SITE}/new"]))
        return read(parts)

    world.web.pages = {"/": FOOD}
    world.ai.read_menu = change_then_read
    assert world.read_menus() == (["Cafe A: another check or an import was faster"], {"not read": 1})
    assert world.get(cafe).website == f"{SITE}/new" and world.checked(cafe) is None and not world.dishes(cafe)


def test_check_that_died(world):
    """Its pod is gone, so nobody saves how it ended: after 6 hours another one checks the restaurant."""
    world.web.pages = {"/": FOOD}
    cafe = world.add()
    slow = world.app.restaurants.save(world.get(cafe).start_check(world.clock()))
    assert world.read_menus() == NOTHING
    world.clock.later(hours=6)
    assert world.read_menus()[0] == ["Cafe A: 5 dishes"]
    with pytest.raises(StaleRestaurant):  # it was only slow
        world.app.restaurants.save(slow.fail_check([], ""))
    assert world.checked(cafe) == "found"
