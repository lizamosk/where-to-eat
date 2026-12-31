from contextlib import contextmanager

import httpx2
import psycopg
import pytest

from tests.fakes import FOOD, FOOD_IN_ENGLISH, SITE, links_to

MODEL = "mistralai/mistral-5-flash"


def searches(world):
    return world.sql("SELECT created_at, city, dish, result, total_ms, attributes FROM searches ORDER BY created_at")


def job_runs(world):
    return world.sql("SELECT job, created_at, total_ms, attributes FROM job_runs ORDER BY created_at")


@contextmanager
def without_table(world, table):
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
    assert row["created_at"] <= world.clock.now and row["total_ms"] > 0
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


def test_a_too_long_answer_to_a_search_is_not_about_a_menu(world):
    world.ai.search = world.ai.reply("too long")
    assert world.ask().status_code == 502
    [row] = searches(world)
    assert (row["result"], row["attributes"]["error"].split(":")[0]) == ("ai_failed", "AnswerTooLong")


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


def test_each_run_of_a_job_is_saved(world):
    world.overture.places = [("Cafe A", 39.4, ["https://a.example/"])]
    world.web.pages = {"/": "<p>Soup 1,00</p>"}
    world.ai.broken_by = "Soup"
    world.work()
    imported, read = job_runs(world)
    assert (imported["job"], read["job"]) == ("import-overture", "read-menus")
    assert imported["attributes"] == {"counts": {"new": 1, "merged": 0, "known": 0, "new_website": 0, "deleted": 0}}
    assert read["attributes"] == {
        "counts": {"failed": 1},
        "errors": {"AiLimitReached: ModelQuotaExceededError": 1},
        "cost_usd": "0",
        "repeated_menus": 0,
    }
    assert read["created_at"] <= world.clock.now and read["total_ms"] > 0


def test_what_the_menus_cost(world):
    """A repeated menu is not saved, and a failed answer costs too: both are paid again at the next check."""
    world.web.pages = {
        "/": links_to("/carta", "/tourist-menu"),
        "/carta": FOOD,
        "/tourist-menu": FOOD_IN_ENGLISH,
        "/long": "<p>Long 1,00</p>",
    }
    read = world.ai.read_lines
    world.ai.read_menu = lambda parts: "too long" if "Long" in parts[0] else read(parts)
    world.add()
    world.add("Long", website=f"{SITE}/long", at=(39.5, 0))
    world.work()
    world.clock.later(days=90)
    world.work()
    runs = [row["attributes"] for row in job_runs(world) if row["job"] == "read-menus"]
    assert [(run["cost_usd"], run["repeated_menus"]) for run in runs] == [("0.0036", 1), ("0.0024", 1)]


def test_an_import_that_stops_with_an_error(world):
    world.overture.error = ConnectionError()
    world.work()
    [row] = job_runs(world)
    assert (row["job"], row["attributes"]) == ("import-overture", {"error": "ConnectionError"})


@pytest.mark.parametrize(
    ("table", "logged"),
    [("job_runs", "Could not save the run of the job"), ("searches", "Could not forget old searches")],
)
def test_the_worker_goes_on_when_statistics_fail(world, caplog, table, logged):
    world.overture.places = [("Cafe A", 39.4)]
    with without_table(world, table):
        world.work()
    assert world.named("Cafe A")
    assert logged in caplog.text


def test_old_searches_are_forgotten_also_when_the_run_can_not_be_saved(world):
    world.discover("soup")
    world.clock.later(days=366)
    with without_table(world, "job_runs"):
        world.work()
    assert searches(world) == []


def test_searches_are_forgotten_after_a_year(world):
    world.discover("soup")
    world.clock.later(days=300)
    world.discover("paella")
    world.clock.later(days=66)
    world.work()
    assert [row["dish"] for row in searches(world)] == ["paella"]
