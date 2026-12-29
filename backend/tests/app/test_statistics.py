"""What is saved about searches and job runs."""

import sqlite3
from contextlib import contextmanager

import httpx2
import psycopg
import pytest

from where_to_eat.entrypoints import jobs

MODEL = "mistralai/mistral-5-flash"


def searches(world):
    return world.sql("SELECT searched_at, city, dish, result, total_ms, attributes FROM searches ORDER BY searched_at")


def job_runs(world):
    return world.sql("SELECT job, started_at, total_ms, attributes FROM job_runs ORDER BY started_at")


@contextmanager
def without_table(world, table):
    """A database that fails at this table."""
    world.sql(f"ALTER TABLE {table} RENAME TO gone")
    try:
        yield
    finally:
        world.sql(f"ALTER TABLE gone RENAME TO {table}")


def test_a_search_with_dishes(world):
    cafe = world.add_with_menu("Cafe A", "Soup", "Onion soup")
    world.add("Soup House")
    world.ai.search = {"groups": [["soup", "sopa"]], "main": "soup", "similar": ["ramen"]}
    world.discover("  SOUP ", "valencia , es")
    [row] = searches(world)
    assert (row["city"], row["dish"], row["result"]) == ("valencia , es", "SOUP", "found")
    assert row["searched_at"] <= world.clock.now and row["total_ms"] > 0
    attributes = row["attributes"]
    assert attributes.pop("ai_ms") > 0
    assert attributes == {
        "city_id": str(world.city().id),
        "words": {
            "groups": [["soup", "sopa"]],
            "main": "soup",
            "wider": [],
            "diets": [],
            "cooking": [],
            "similar": ["ramen"],
        },
        "dishes": {"exact": 2, "similar": 0, "alternative": 0, "near": 0, "partial": 0},
        "places": 1,
        "maybe": 1,
        "restaurant_ids": [str(cafe)],
        "remembered": False,
        "ai_model": MODEL,
        "input_tokens": 1,
        "output_tokens": 1,
    }


def test_an_answer_of_the_ai_that_was_remembered(world):
    world.discover("soup")
    world.discover("soup")
    first, second = (row["attributes"] for row in searches(world))
    assert (first["remembered"], second["remembered"]) == (False, True)
    assert second["words"] == first["words"]
    assert not {"ai_ms", "input_tokens", "output_tokens"} & second.keys()


def test_a_failed_answer_of_the_ai_is_asked_again(world):
    answer, world.ai.search = world.ai.search, httpx2.Response(500)
    assert world.ask().status_code == 502
    world.ai.search = answer
    world.discover()
    assert [row["attributes"]["remembered"] for row in searches(world)] == [False, False]


@pytest.mark.parametrize(
    ("dishes", "names", "result"),
    [
        (["Tiramisu"], [], "weak_only"),
        ([], ["Berry House"], "maybe_only"),
        ([], [], "nothing"),
    ],
)
def test_a_search_without_the_dish(world, dishes, names, result):
    if dishes:
        world.add_with_menu("Cafe A", *dishes)
    for name in names:
        world.add(name)
    world.ai.search = {"groups": [["berry"], ["tiramisu"]], "main": "tiramisu"}
    world.discover("berry tiramisu")
    [row] = searches(world)
    assert row["result"] == result


def test_not_a_dish(world):
    world.ai.search = {}
    assert world.ask("abcde").status_code == 400
    [row] = searches(world)
    attributes = row["attributes"]
    assert (row["dish"], row["result"], attributes["error"]) == ("abcde", "not_a_dish", "NotADish")
    assert (attributes["input_tokens"], attributes["output_tokens"]) == (1, 1)
    assert "words" not in attributes and "places" not in attributes


def test_unknown_city(world):
    assert world.ask("so\0up", "Atlan\0tis").status_code == 400
    [row] = searches(world)
    assert (row["city"], row["dish"], row["result"]) == ("Atlantis", "soup", "unknown_city")
    assert row["attributes"] == {"ai_model": MODEL, "error": "UnknownCity"}


@pytest.mark.parametrize(
    ("status", "answer", "result", "error"),
    [
        (402, 429, "ai_limit", "AiLimitReached: ModelQuotaExceededError"),
        (500, 502, "ai_failed", "AiError: ModelServerError"),
    ],
)
def test_the_ai_failed(world, status, answer, result, error):
    world.ai.search = httpx2.Response(status, json={"error": {"code": status, "message": "about soup"}})
    assert world.ask().status_code == answer
    [row] = searches(world)
    assert (row["result"], row["attributes"]["error"]) == (result, error)
    assert row["attributes"]["ai_ms"] > 0


def test_our_own_error_reaches_the_api_unchanged(world):
    with without_table(world, "dishes"), pytest.raises(psycopg.errors.UndefinedTable):
        world.ask()
    [row] = searches(world)
    assert (row["result"], row["attributes"]["error"]) == ("error", "UndefinedTable")


def test_a_search_is_answered_also_when_it_can_not_be_saved(world, caplog):
    world.add_with_menu("Cafe A", "Soup")
    with without_table(world, "searches"):
        assert [place["name"] for place in world.discover()["places"]] == ["Cafe A"]
        assert world.ask(city="Atlantis").status_code == 400
    assert caplog.text.count("Could not save the search") == 2
    assert searches(world) == []


def run(world, *arguments):
    return jobs.run(jobs.parser().parse_args(arguments), world.app)


def test_each_run_of_a_job_is_saved(world):
    world.import_places(("Cafe A", 39.4, ["https://a.example/"]))
    run(world, "import-overture", str(world.folder / "overture.db"))
    world.web.pages = {"/": "<p>Soup 1,00</p>"}
    world.ai.broken_by = "Soup"
    run(world, "read-menus")
    imported, read = job_runs(world)
    assert (imported["job"], read["job"]) == ("import-overture", "read-menus")
    assert imported["attributes"] == {"counts": {"new": 0, "merged": 0, "known": 1, "new_website": 0, "removed": 0}}
    assert read["attributes"] == {"counts": {"failed": 1}, "errors": {"AiLimitReached: ModelQuotaExceededError": 1}}
    assert read["started_at"] <= world.clock.now and read["total_ms"] > 0


def test_a_job_that_stops_with_an_error(world):
    with pytest.raises(sqlite3.OperationalError):
        run(world, "import-overture", str(world.folder / "missing.db"))
    [row] = job_runs(world)
    assert (row["job"], row["attributes"]) == ("import-overture", {"error": "OperationalError"})


@pytest.mark.parametrize(
    ("table", "logged"),
    [("job_runs", "Could not save the run of the job"), ("searches", "Could not forget old searches")],
)
def test_a_job_ends_as_before_when_statistics_fail(world, caplog, capsys, table, logged):
    world.import_places(("Cafe A", 39.4))
    with without_table(world, table):
        assert run(world, "import-overture", str(world.folder / "overture.db")) == 0
        with pytest.raises(sqlite3.OperationalError):
            run(world, "import-overture", str(world.folder / "missing.db"))
    assert capsys.readouterr().out.startswith("0 new, 0 merged, 1 known")
    assert logged in caplog.text


def test_old_searches_are_forgotten_also_when_the_run_can_not_be_saved(world):
    world.discover("soup")
    world.clock.later(days=366)
    with without_table(world, "job_runs"):
        run(world, "read-menus")
    assert searches(world) == []


def test_searches_are_forgotten_after_a_year(world):
    world.discover("soup")
    world.clock.later(days=300)
    world.discover("paella")
    world.clock.later(days=66)
    run(world, "read-menus")
    assert [row["dish"] for row in searches(world)] == ["paella"]
