from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid7

import pytest

from tests.domain.test_menu import menu_of
from where_to_eat.domain.geography import City, Coordinates
from where_to_eat.domain.restaurant import (
    FINDER_VERSION,
    Checking,
    Deleted,
    Failed,
    InvalidRestaurant,
    New,
    Problem,
    Ready,
    Reason,
    Restaurant,
    Summary,
    TooManyDeleted,
    after_import,
    refuse_mass_deletion,
    start_check,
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


def with_status(status):
    return replace(NEW, status=status, menus=(MENU,) if isinstance(status, Ready) else ())


def started(restaurant, now):
    return replace(restaurant, status=start_check(restaurant.status, now))


@pytest.mark.parametrize("change", [{"name": " "}, {"website": "ftp://a.example"}, {"status": Ready(NOW)}])
def test_invalid_restaurant(change):
    with pytest.raises(InvalidRestaurant):
        replace(NEW, **change)


@pytest.mark.parametrize(
    ("problems", "expected"),
    [
        (set(), Reason.NO_MENU),
        ({Problem.DOWN}, Reason.UNREACHABLE),
        ({Problem.DOWN, Problem.BLOCKED}, Reason.BLOCKED),
        ({Problem.DOWN, Problem.BLOCKED, Problem.NO_DOMAIN}, Reason.UNREACHABLE),
    ],
)
def test_result_without_a_menu(problems, expected):
    done = started(NEW, NOW).finish_check([], ["page"], problems)
    assert done.status.reason is expected and done.pages_without_menu == {"page"}
    kept = check(with_status(Ready(NOW)), NOW, *problems)
    assert kept.menus == (MENU,)  # old dishes stay
    assert kept.status == (done.status if problems else Ready(NOW))


def check(restaurant, now, *problems):
    return started(restaurant, now).finish_check([], [], set(problems))


def no_domain(at, reason, since=NOW):
    return Failed(at, reason, no_domain_since=since)


def test_website_is_gone_after_a_day_without_a_domain():
    first = check(NEW, NOW, Problem.NO_DOMAIN)
    assert first.status == no_domain(NOW, Reason.UNREACHABLE)
    soon = check(first, NOW + DAY / 2, Problem.NO_DOMAIN)
    assert soon.status == no_domain(NOW + DAY / 2, Reason.UNREACHABLE)
    gone = check(soon, NOW + DAY, Problem.NO_DOMAIN)
    assert gone.status == no_domain(NOW + DAY, Reason.WEBSITE_GONE)
    assert check(gone, NOW + 2 * DAY, Problem.NO_DOMAIN).status == no_domain(NOW + 2 * DAY, Reason.WEBSITE_GONE)
    for between in (Problem.DOWN, Problem.BLOCKED):  # the domain was there
        back = check(first, NOW + DAY, between)
        assert check(back, NOW + 2 * DAY, Problem.NO_DOMAIN).status == no_domain(
            NOW + 2 * DAY, Reason.UNREACHABLE, since=NOW + 2 * DAY
        )


def test_failed_check():
    failed = started(NEW, NOW + DAY).fail_check(["page"])
    assert failed.status == Failed(NOW + DAY, Reason.ERROR) and failed.pages_without_menu == {"page"}


@pytest.mark.parametrize("end", [lambda it: it.finish_check([], [], set()), lambda it: it.fail_check([])])
def test_only_a_started_check_can_end(end):
    with pytest.raises(InvalidRestaurant, match="Cafe is not being checked"):
        end(NEW)


def test_another_website():
    ready = with_status(Ready(NOW))
    moved = ready.change_website("https://b.example/")
    assert (moved.status, moved.menus) == (New(), (MENU,))  # they stay until the new website is read
    corrected = ready.correct_website(None)
    assert (corrected.status, corrected.menus, corrected.website) == (New(), (), None)


@pytest.mark.parametrize("status", [New(), Checking(NOW), Ready(NOW), Failed(NOW, Reason.NO_MENU)])
def test_only_a_listed_restaurant_stays(status):
    assert after_import(status, is_listed=True) == status
    assert after_import(status, is_listed=False) == Deleted()


def test_a_deleted_restaurant_that_is_listed_again():
    assert after_import(Deleted(), is_listed=True) == New()
    assert after_import(Deleted(), is_listed=False) == Deleted()


def test_no_import_deletes_more_than_half():
    a, b, c, d = (uuid7() for _ in range(4))
    refuse_mass_deletion(before=set(), after=set())
    refuse_mass_deletion(before={a, b, c, d}, after={a, b})
    with pytest.raises(TooManyDeleted, match="3 of 4"):
        refuse_mass_deletion(before={a, b, c, d}, after={a})


OLD = NOW - timedelta(days=90)
FINAL = (Reason.NO_MENU, Reason.BLOCKED, Reason.WEBSITE_GONE)


def is_due(status, **more):
    known = {"name": "Cafe", "website": "https://a.example", "kinds": ("restaurant",), "has_old_reading": False}
    return Summary(id=uuid7(), status=status, **known | more).is_due(NOW)


@pytest.mark.parametrize(
    ("status", "dish_count", "expected"),
    [
        (New(), 0, True),
        (New(), 9, True),  # another website
        (Checking(NOW - timedelta(hours=5)), 0, False),
        (Checking(NOW - timedelta(hours=6)), 0, True),
        (Failed(NOW, Reason.ERROR), 0, False),
        (Failed(NOW - timedelta(days=1), Reason.ERROR), 0, True),
        (Failed(NOW - timedelta(days=6), Reason.UNREACHABLE), 0, False),
        (Failed(NOW - timedelta(days=7), Reason.UNREACHABLE), 0, True),
        *[(Failed(NOW, reason), 0, False) for reason in FINAL],
        *[(Failed(OLD, reason), 0, True) for reason in FINAL],
        (Failed(NOW, Reason.NO_MENU, FINDER_VERSION - 1), 0, True),
        (Deleted(), 9, False),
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
    old = {"kinds": None, "website": None, "dish_count": 9, "has_old_reading": True}
    assert is_due(Ready(NOW - timedelta(days=7)), **old)
    assert not is_due(Ready(NOW - timedelta(days=6)), **old)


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
    assert is_due(New(), name=name, kinds=kinds, dish_count=dish_count, has_old_reading=True) == expected
