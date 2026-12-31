import json
import signal
import socket
import subprocess
import sys
from contextlib import closing
from datetime import datetime

import httpx2
import pytest

from tests.fakes import FOOD, SITE, FakeOverture, StopWhenIdle
from where_to_eat.adapters.overture import is_open_food_place
from where_to_eat.application.work import BATCH
from where_to_eat.entrypoints.settings import BadSettings, Settings

URL = "postgresql://localhost/x"


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {"DATABASE_URL": URL},
        {"DATABASE_URL": "sqlite:///x", "AI_API_KEY": "x"},
        {"DATABASE_URL": URL, "AI_API_KEY": "x", "MAX_WORKERS": "0"},
        {"DATABASE_URL": URL, "AI_API_KEY": "x", "MAX_WORKERS": "many"},
    ],
)
def test_bad_settings_stop_the_start(environment):
    with pytest.raises(BadSettings):
        Settings.read(environment)


def test_worker(world):
    world.overture.places = [("Cafe A", 39.4, [f"{SITE}/a"]), ("Cafe B", 39.5, [f"{SITE}/b"])]
    world.web.pages = {"/a": FOOD, "/b": FOOD}
    world.work()
    assert world.checked(world.named("Cafe A")) == world.checked(world.named("Cafe B")) == "found"


def test_a_source_is_imported_once_a_day(world, caplog):
    world.overture.places = [("Cafe A", 39.4)]
    world.work()
    world.overture.places = [("Cafe A", 39.4), ("Cafe B", 39.5)]
    with closing(world.pod()) as other, caplog.at_level("INFO"):
        other.work(StopWhenIdle())
    assert "overture: import skipped" in caplog.text
    assert not world.sql("SELECT 1 FROM restaurants WHERE name = 'Cafe B'")
    world.clock.later(days=1)
    world.work()
    assert world.named("Cafe B")


def test_menus_are_read_also_when_an_import_fails(world, caplog):
    cafe = world.add()
    world.web.pages = {"/": FOOD}
    world.overture.error = ConnectionError("Overture is down")
    world.work()
    assert world.checked(cafe) == "found"
    assert "Overture is down" in caplog.text


def test_a_failed_import_is_tried_again_after_an_hour(world):
    world.overture.places = [("Cafe A", 39.4)]
    world.overture.error = ConnectionError()
    world.work()
    world.overture.error = None
    world.work()
    assert not world.sql("SELECT 1 FROM restaurants")
    world.clock.later(hours=1)
    world.work()
    assert world.named("Cafe A")


def test_worker_reads_all_batches(world):
    for number in range(BATCH + 1):
        world.add(f"Cafe {number}", website=f"{SITE}/{number}", at=(39 + number / 100, 0))
    world.work()
    assert world.sql("SELECT reason, count(*) FROM menu_checks GROUP BY 1") == [
        {"reason": "page_missing", "count": BATCH + 1}
    ]


@pytest.mark.parametrize(
    ("page", "ai_error", "reason"),
    [(FOOD, httpx2.Response(401), "error"), (503, None, "unreachable")],
)
def test_worker_waits_when_nothing_works(world, page, ai_error, reason):
    """An outage must not mark all restaurants as failed."""
    world.ai.read_menu = lambda _: ai_error
    for number in range(BATCH + 1):
        world.add(f"Cafe {number}", website=f"{SITE}/{number}", at=(39 + number / 100, 0))
        world.web.pages[f"/{number}"] = page
    world.work()
    assert world.sql("SELECT reason, count(*) FROM menu_checks GROUP BY 1") == [{"reason": reason, "count": BATCH}]


def test_worker_waits_when_the_ai_limit_is_used(world):
    """Or it would go through all restaurants, and mark those with a new menu as failed."""
    for number in range(BATCH):
        world.add(f"Cafe {number}", website=f"{SITE}/{number}", at=(39 + number / 100, 0))
    world.web.pages, world.ai.broken_by = {f"/{BATCH - 1}": FOOD}, "Sopa"
    last = world.add("Last", website=f"{SITE}/last", at=(39.9, 0))
    world.work()
    assert world.checked(last) is None


def test_worker_waits_when_every_answer_of_the_ai_is_too_long(world):
    """Something is wrong with the AI: do not pay for all restaurants."""
    for number in range(BATCH + 1):
        world.add(f"Cafe {number}", website=f"{SITE}/{number}", at=(39 + number / 100, 0))
    world.web.pages = {f"/{number}": f"<p>Dish {number} 1,00</p>" for number in range(BATCH + 1)}
    world.ai.read_menu = lambda _: "too long"
    world.work()
    assert len(world.ai.menus) == BATCH


def test_worker_finishes_what_it_has_started(world):
    stop = StopWhenIdle()
    read = world.ai.read_lines

    def stop_then_read(parts):
        stop.set()
        return read(parts)

    world.ai.read_menu = stop_then_read
    world.web.pages = {"/": FOOD}
    keys = [world.add(f"Cafe {number}", at=(39 + number, 0)) for number in range(2)]
    world.app.work(stop)
    assert [world.checked(key) for key in keys] == ["found", None]


def test_process_stops_when_it_is_asked_to(world):
    world.work()  # so that the process has nothing to import
    environment = {"DATABASE_URL": world.database, "AI_API_KEY": "x"}
    command = [sys.executable, "-c", "from where_to_eat.entrypoints.worker import main; main()"]
    with subprocess.Popen(command, env=environment, stderr=subprocess.PIPE, text=True) as process:
        time, level, host, thread, _, message = process.stderr.readline().split(maxsplit=5)
        assert datetime.fromisoformat(time).tzinfo
        assert (level, host, thread, message) == (
            "INFO",
            socket.gethostname(),
            "MainThread",
            "The worker has started\n",
        )
        process.send_signal(signal.SIGTERM)
        assert "asked to stop" in process.communicate(timeout=30)[1]
        assert process.returncode == 0


def test_which_overture_places_we_take():
    place = FakeOverture.place("o1", "A", 39.4)
    assert is_open_food_place(place) and is_open_food_place(place | {"operating_status": "open"})
    for change in (
        {"confidence": 0.95},
        {"confidence": None},
        {"taxonomy": None},
        {"taxonomy": {"hierarchy": ["shopping", "food_and_beverage_store", "grocery_store"]}},
        {"operating_status": "permanently_closed"},
        {"operating_status": "temporarily_closed"},
        {"names": None},
    ):
        assert not is_open_food_place(place | change), json.dumps(change)
