"""The state machines: what may follow what, and calls that come twice or too late."""

import threading
from concurrent.futures import ThreadPoolExecutor
from itertools import product

import pytest

import db
import menus
import states
from helpers import add_restaurant, city, load, place, restaurant, save_menu

RESTAURANT = ("new", "no_website", "checking", "ready", "no_menu", "blocked", "unreachable", "website_gone", "failed")
ALLOWED = {
    "restaurants": {("new", "checking"), ("no_website", "checking"), ("new", "no_website"), ("no_website", "new")}
    | {("checking", result) for result in RESTAURANT[3:]}
    | {(result, new) for result in RESTAURANT[3:] for new in ("checking", "new", "no_website")},
    "searches": {("searching", "done"), ("searching", "failed")},
}
EVERY = [
    (table, old, new)
    for table, names in {
        "restaurants": RESTAURANT,
        "searches": ("searching", "done", "failed"),
    }.items()
    for old, new in product(names, names)
]


def add_row(table, state):
    if table == "restaurants":
        add_restaurant("A")
        checked = "NULL" if state in ("new", "no_website") else "now()"
        return db.sql(f"UPDATE restaurants SET state = %s, checked_at = {checked} RETURNING *", state)[0]
    ends, error = ("NULL" if state == "searching" else "now()"), ("x" if state == "failed" else None)
    query = f"INSERT INTO searches (city_id, dish, state, error, expires_at) VALUES (%s, 'soup', %s, %s, {ends}) RETURNING *"
    return db.sql(query, city()["id"], state, error)[0]


@pytest.mark.parametrize(("table", "old", "new"), EVERY)
def test_every_move(table, old, new):
    row, more = add_row(table, old), {}
    if new == "checking":
        more = {"checked_at": states.NOW}
    elif new in ("new", "no_website"):
        more = {"checked_at": None}
    elif table == "searches":
        more = {"expires_at": states.NOW, "error": "x" if new == "failed" else None}
    if (old, new) in ALLOWED[table]:
        moved = states.move(table, row, new, **more)
        assert moved["state"] == new and moved["updated_at"] > row["updated_at"]
    else:
        with pytest.raises(states.InvalidMove):
            states.move(table, row, new, **more)
        assert db.sql(f"SELECT * FROM {table}") == [row]


def test_tables_and_code_know_the_same_states():
    for table, moves in states.MOVES.items():
        [check] = db.sql(
            "SELECT pg_get_constraintdef(oid) AS text FROM pg_constraint WHERE conrelid = %s::regclass AND contype = 'c' "
            "AND pg_get_constraintdef(oid) LIKE %s AND pg_get_constraintdef(oid) NOT LIKE %s",
            table,
            "%state = ANY%",
            "%checked_at%",  # the rule about never checked ones lists only some
        )
        names = set(moves) | {new for allowed in moves.values() for new in allowed}
        assert {part.split("'")[0] for part in check["text"].split("'")[1::2]} == names


def test_same_call_twice():
    row = add_restaurant("A")
    assert states.move("restaurants", row, "checking", checked_at=states.NOW)
    assert states.move("restaurants", row, "checking", checked_at=states.NOW) is None


def test_only_one_of_many_gets_it():
    row, together = add_restaurant("A"), threading.Barrier(8)

    def take(_):
        together.wait(5)
        return states.move("restaurants", row, "checking", checked_at=states.NOW)

    with ThreadPoolExecutor(8) as pool:
        assert sum(bool(taken) for taken in pool.map(take, range(8))) == 1


def test_stuck_check():
    """The server stopped in the middle: after 10 minutes the next search can check again."""
    row = states.move("restaurants", add_restaurant("A"), "checking", checked_at=states.NOW)
    states.fail_stuck()
    assert restaurant("A")["state"] == "checking"  # it can still work
    db.sql("UPDATE restaurants SET checked_at = now() - interval '11 minutes'")
    states.fail_stuck()
    assert restaurant("A")["state"] == "failed" and not menus.is_fresh(restaurant("A"))
    assert states.move("restaurants", row, "ready") is None  # the old worker is too late
    assert states.move("restaurants", restaurant("A"), "checking", checked_at=states.NOW)


def test_stuck_search():
    search = add_row("searches", "searching")
    db.sql("UPDATE searches SET created_at = now() - interval '7 minutes'")
    states.fail_stuck()
    [stopped] = db.sql("SELECT * FROM searches WHERE id = %s", search["id"])
    assert (stopped["state"], stopped["error"]) == ("failed", states.STOPPED) and stopped["expires_at"]


def test_late_menu_does_not_replace_a_newer_one(monkeypatch):
    """A slow worker comes back after somebody else has read the menu."""
    save_menu("A", "Old soup")
    slow = place("A")

    def read(*_):  # while the slow one reads, its time ends and another one finishes
        db.sql("UPDATE restaurants SET checked_at = now() - interval '11 minutes'")
        states.fail_stuck()
        save_menu("A", "New soup")
        late = {"name": "Late soup", "name_original": "Late", "ingredients": [], "price": None, "currency": None}
        return {"hash": "late", "dishes": [late], "name": None, "language": None}

    monkeypatch.setattr(
        menus, "download", lambda url: {"url": url, "text": "Late", "files": [], "down": False, "links": []}
    )
    monkeypatch.setattr(menus, "read_menu", read)
    menus.update(slow, lambda *_: iter([("website", ["https://a.example/"])]))
    assert [dish["name"] for dish in load("A")["dishes"]] == ["New soup"]
    assert restaurant("A")["state"] == "ready"


def test_error_in_a_check_does_not_leave_it_stuck(monkeypatch):
    save_menu("A", "Soup")

    def broken(menu, place):
        raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        menus.update(place("A"), broken)
    assert restaurant("A")["state"] == "failed" and load("A")["dishes"]
    # and also when the tables refuse the menu
    dish = {
        "name": "Soup",
        "name_original": "Sopa",
        "ingredients": [],
        "price": 1,
        "currency": "EUR",
        "diets": ["keto"],
    }
    monkeypatch.setattr(
        menus, "download", lambda url: {"url": url, "text": "Soup", "files": [], "down": False, "links": []}
    )
    monkeypatch.setattr(
        menus, "read_menu", lambda *_: {"hash": "new", "dishes": [dish], "name": None, "language": None}
    )
    with pytest.raises(Exception, match="dishes_diets_check"):
        menus.update(place("A"), lambda *_: iter([("website", ["https://a.example/"])]))
    assert restaurant("A")["state"] == "failed" and load("A")["dishes"][0]["diets"] is None
