from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid7

import pytest

from tests.domain.test_menu import menu_of
from where_to_eat.domain.geography import City, Coordinates
from where_to_eat.domain.restaurant import (
    FINDER_VERSION,
    Failed,
    Found,
    InvalidRestaurant,
    Reason,
    Restaurant,
    Running,
    State,
    Summary,
    TooManyDeleted,
    refuse_mass_deletion,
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


FOUND = replace(NEW, menus=(MENU,), last_check=Found(NOW))


@pytest.mark.parametrize("change", [{"name": " "}, {"website": "ftp://a.example"}, {"last_check": Found(NOW)}])
def test_invalid_restaurant(change):
    with pytest.raises(InvalidRestaurant):
        replace(NEW, **change)


@pytest.mark.parametrize(
    ("problems", "expected"),
    [
        ({}, Failed(NOW, Reason.NO_MENU)),
        ({Reason.NO_MENU: "empty"}, Failed(NOW, Reason.NO_MENU, error="empty")),
        ({Reason.PAGE_MISSING: "404", Reason.UNREACHABLE: "500"}, Failed(NOW, Reason.UNREACHABLE, 1, error="500")),
        ({Reason.UNREACHABLE: "500", Reason.BLOCKED: "403"}, Failed(NOW, Reason.UNREACHABLE, 1, error="500")),
        ({Reason.BLOCKED: "403", Reason.NO_DOMAIN: "a.example"}, Failed(NOW, Reason.NO_DOMAIN, 1, error="a.example")),
    ],
)
def test_check_without_a_menu(problems, expected):
    failed = NEW.start_check(NOW).finish_check([], ["page"], problems)
    assert failed.last_check == expected and failed.pages_without_menu == {"page"}
    kept = FOUND.start_check(NOW).finish_check([], [], problems)
    assert (kept.last_check, kept.menus) == (expected, (MENU,))  # old dishes stay


def test_a_website_that_stays_down_is_opened_less_often():
    cafe, waits = NEW, []
    for reason in [Reason.NO_DOMAIN, Reason.UNREACHABLE, *[Reason.NO_DOMAIN] * 4]:
        cafe = cafe.start_check(NOW).start_check(NOW)  # the first of these two checks has died
        cafe = cafe.finish_check([], [], {reason: ""})
        waits.append(cafe.last_check.retry_after.days)
    assert waits == [7, 14, 28, 56, 90, 90]
    up = cafe.start_check(NOW).finish_check([], [], {})
    assert up.start_check(NOW).finish_check([], [], {Reason.UNREACHABLE: ""}).last_check.retry_after == 7 * DAY


@pytest.mark.parametrize(("reason", "times_down"), [(Reason.UNREACHABLE, 0), (Reason.NO_MENU, 1)])
def test_only_a_website_that_is_down_counts_the_times(reason, times_down):
    with pytest.raises(InvalidRestaurant):
        Failed(NOW, reason, times_down)


def test_failed_check():
    failed = NEW.start_check(NOW + DAY).fail_check(["page"], "AiError")
    assert failed.last_check == Failed(NOW + DAY, Reason.ERROR, error="AiError", times_failed=1)
    assert failed.pages_without_menu == {"page"}


def test_a_check_that_always_fails_is_tried_less_often():
    cafe, waits = NEW, []
    for _ in range(9):
        cafe = cafe.start_check(NOW).fail_check([], "AiError")
        waits.append(cafe.last_check.retry_after.days)
    assert waits == [1, 2, 4, 8, 16, 32, 64, 90, 90]
    limited = cafe.start_check(NOW).fail_check([], "AiLimitReached", is_ai_limit=True)
    assert limited.last_check.retry_after == DAY  # not the fault of this restaurant
    worked = cafe.start_check(NOW).finish_check([], [], {})
    assert worked.start_check(NOW).fail_check([], "AiError").last_check.retry_after == DAY


def test_only_an_error_counts_the_failures():
    with pytest.raises(InvalidRestaurant):
        Failed(NOW, Reason.NO_MENU, times_failed=1)


@pytest.mark.parametrize("end", [lambda it: it.finish_check([], [], {}), lambda it: it.fail_check([], "")])
def test_only_a_started_check_can_end(end):
    with pytest.raises(InvalidRestaurant, match="Cafe is not being checked"):
        end(NEW)


def test_another_website():
    moved = FOUND.change_website("https://b.example/")
    assert (moved.last_check, moved.menus) == (None, (MENU,))  # they stay until the new website is read
    corrected = FOUND.correct_website(None)
    assert (corrected.last_check, corrected.menus, corrected.website) == (None, (), None)


def test_no_import_deletes_more_than_half():
    a, b, c, d = (uuid7() for _ in range(4))
    refuse_mass_deletion(before=set(), after=set())
    refuse_mass_deletion(before={a, b, c, d}, after={a, b})
    with pytest.raises(TooManyDeleted, match="3 of 4"):
        refuse_mass_deletion(before={a, b, c, d}, after={a})


OLD = NOW - timedelta(days=90)
FINAL = (Reason.NO_MENU, Reason.BLOCKED, Reason.PAGE_MISSING)


def is_due(last_check, **more):
    known = {
        "website": "https://a.example",
        "state": State.ACTIVE,
        "version": 1,
        "dish_count": 0,
        "has_old_reading": False,
    }
    return Summary(name="Cafe", last_check=last_check, **{"id": uuid7()} | known | more).is_due(NOW)


@pytest.mark.parametrize(
    ("last_check", "dish_count", "expected"),
    [
        (None, 0, True),
        (None, 9, True),  # another website
        (Running(NOW - timedelta(hours=5)), 0, False),
        (Running(NOW - timedelta(hours=6)), 0, True),
        (Failed(NOW, Reason.ERROR), 0, False),
        (Failed(NOW - timedelta(days=1), Reason.ERROR), 0, True),
        (Failed(NOW - timedelta(days=6), Reason.UNREACHABLE, 1), 0, False),
        (Failed(NOW - timedelta(days=7), Reason.UNREACHABLE, 1), 0, True),
        *[(Failed(NOW, reason), 0, False) for reason in FINAL],
        *[(Failed(OLD, reason), 0, True) for reason in FINAL],
        (Failed(NOW, Reason.NO_MENU, finder_version=FINDER_VERSION - 1), 0, True),
        (Found(NOW), 1, False),
        (Found(OLD), 9, True),
        (Found(NOW, FINDER_VERSION - 1), 4, True),  # a tiny menu, and we look in a better way now
        (Found(NOW, FINDER_VERSION - 1), 5, False),
    ],
)
def test_when_to_check(last_check, dish_count, expected):
    assert is_due(last_check, dish_count=dish_count) == expected
    assert is_due(last_check, dish_count=dish_count, website=None) == (expected and dish_count > 0)
    assert not is_due(last_check, dish_count=dish_count, state=State.DELETED)


def test_old_reading_is_due():
    old = {"id": UUID(int=NOW.toordinal()), "website": None, "dish_count": 9, "has_old_reading": True}
    assert is_due(Found(NOW - timedelta(days=7)), **old)
    assert not is_due(Found(NOW - timedelta(days=6)), **old)
    assert is_due(Failed(NOW - timedelta(days=7), Reason.NO_MENU), **old)
    assert not is_due(Failed(NOW - timedelta(days=7), Reason.BLOCKED), **old)


def test_old_readings_are_spread_over_30_days():
    """Or a new READER_VERSION is paid for all menus at once, also if it is a mistake."""
    menus = [
        Summary(UUID(int=number), "Cafe", None, State.ACTIVE, Found(NOW - 7 * DAY), 1, 9, has_old_reading=True)
        for number in range(300)
    ]
    days = [{menu.id for menu in menus if menu.is_due(NOW + number * DAY)} for number in range(30)]
    assert {len(day) for day in days} == {10} and len(set().union(*days)) == 300
