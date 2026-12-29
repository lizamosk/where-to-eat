from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid7

import pytest

from tests.domain.test_menu import menu_of
from where_to_eat.domain.geography import City, Coordinates
from where_to_eat.domain.restaurant import (
    FINDER_VERSION,
    Blocked,
    CheckFailed,
    InvalidRestaurant,
    NeverChecked,
    NoMenu,
    Problem,
    Ready,
    Restaurant,
    Summary,
    Unreachable,
    WebsiteGone,
)

NOW = datetime(2026, 12, 29, tzinfo=UTC)
DAY = timedelta(days=1)
MENU = menu_of("Soup")
NEW = Restaurant(
    id=uuid7(),
    name="Cafe",
    city=City(uuid7(), "Valencia", "ES"),
    location=Coordinates(39.4, -0.3),
    website="https://a.example/",
)
FINISHED = [Ready(NOW), NoMenu(NOW), Blocked(NOW), Unreachable(NOW), WebsiteGone(NOW, NOW), CheckFailed(NOW)]


def with_status(status):
    return replace(NEW, status=status, menus=(MENU,) if isinstance(status, Ready) else ())


@pytest.mark.parametrize("change", [{"name": " "}, {"website": "ftp://a.example"}, {"status": Ready(NOW)}])
def test_invalid_restaurant(change):
    with pytest.raises(InvalidRestaurant):
        replace(NEW, **change)


@pytest.mark.parametrize(
    ("problems", "expected"),
    [
        (set(), NoMenu),
        ({Problem.DOWN}, Unreachable),
        ({Problem.DOWN, Problem.BLOCKED}, Blocked),
        ({Problem.DOWN, Problem.BLOCKED, Problem.NO_DOMAIN}, Unreachable),
    ],
)
def test_result_without_a_menu(problems, expected):
    done = NEW.finish_check(NOW, [], ["page"], problems)
    assert isinstance(done.status, expected) and done.pages_without_menu == {"page"}
    kept = with_status(Ready(NOW)).finish_check(NOW, [], [], problems)
    assert kept.status == Ready(NOW) and kept.menus == (MENU,)  # old dishes stay


def check(restaurant, now, *problems):
    return restaurant.finish_check(now, [], [], set(problems))


def test_website_is_gone_after_a_day_without_a_domain():
    first = check(NEW, NOW, Problem.NO_DOMAIN)
    assert first.status == Unreachable(NOW, no_domain_since=NOW)
    soon = check(first, NOW + DAY / 2, Problem.NO_DOMAIN)
    assert soon.status == Unreachable(NOW + DAY / 2, no_domain_since=NOW)
    gone = check(soon, NOW + DAY, Problem.NO_DOMAIN)
    assert gone.status == WebsiteGone(NOW + DAY, NOW)
    assert check(gone, NOW + 2 * DAY, Problem.NO_DOMAIN).status == WebsiteGone(NOW + 2 * DAY, NOW)
    for between in (Problem.DOWN, Problem.BLOCKED):  # the domain was there
        back = check(first, NOW + DAY, between)
        assert check(back, NOW + 2 * DAY, Problem.NO_DOMAIN).status == Unreachable(
            NOW + 2 * DAY, no_domain_since=NOW + 2 * DAY
        )


def test_failed_check():
    failed = with_status(Unreachable(NOW)).fail_check(NOW + DAY, ["page"])
    assert failed.status == CheckFailed(NOW + DAY) and failed.pages_without_menu == {"page"}


def test_another_website():
    ready = with_status(Ready(NOW))
    moved = ready.change_website("https://b.example/")
    assert (moved.status, moved.menus) == (Ready(NOW), (MENU,))
    corrected = ready.correct_website(None)
    assert (corrected.status, corrected.menus, corrected.website) == (NeverChecked(), (), None)
    for status in FINISHED[1:]:
        assert with_status(status).change_website("https://b.example/").status == NeverChecked()


OLD = NOW - timedelta(days=90)


def is_due(status, **more):
    known = {"name": "Cafe", "website": "https://a.example", "kinds": ("restaurant",), "has_old_reading": False}
    return Summary(id=uuid7(), status=status, **known | more).is_due(NOW)


@pytest.mark.parametrize(
    ("status", "dish_count", "expected"),
    [
        (NeverChecked(), 0, True),
        (CheckFailed(NOW), 0, True),
        (Unreachable(NOW), 0, True),
        *[(kind, 0, False) for kind in (NoMenu(NOW), Blocked(NOW), WebsiteGone(NOW, NOW))],
        *[(kind, 0, True) for kind in (NoMenu(OLD), Blocked(OLD), WebsiteGone(OLD, OLD))],
        (NoMenu(NOW, FINDER_VERSION - 1), 0, True),
        (Ready(NOW), 1, False),
        (Ready(OLD), 9, True),
        (Ready(NOW, FINDER_VERSION - 1), 4, True),  # a tiny menu, and we look in a better way now
        (Ready(NOW, FINDER_VERSION - 1), 5, False),
    ],
)
def test_when_to_check(status, dish_count, expected):
    assert is_due(status, dish_count=dish_count) == expected
    assert is_due(status, dish_count=dish_count, website=None) == (expected and dish_count > 0)


def test_old_reading_is_due():
    assert is_due(Ready(NOW), kinds=None, website=None, dish_count=9, has_old_reading=True)


@pytest.mark.parametrize(
    ("name", "kinds", "dish_count", "expected"),
    [
        ("Cafe", ["restaurant"], 0, True),
        ("Cafe", None, 0, False),  # not from Overture
        ("Pub", ["alcoholic_beverage_venue"], 0, False),
        ("Pub Grill", ["alcoholic_beverage_venue"], 0, True),
        ("Pub", ["alcoholic_beverage_venue"], 1, True),  # we have read its menu before
    ],
)
def test_only_places_worth_reading_are_due(name, kinds, dish_count, expected):
    assert is_due(NeverChecked(), name=name, kinds=kinds, dish_count=dish_count, has_old_reading=True) == expected
