import json
import subprocess
import sys

import pytest

from tests.fakes import FakeOverture
from where_to_eat.adapters.overture import is_open_food_place
from where_to_eat.entrypoints.settings import BadSettings, Settings

URL = "postgresql://localhost/x"


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {"DATABASE_URL": "sqlite:///x"},
        {"DATABASE_URL": URL, "MAX_WORKERS": "0"},
        {"DATABASE_URL": URL, "MAX_WORKERS": "many"},
    ],
)
def test_bad_settings_stop_the_start(environment):
    with pytest.raises(BadSettings):
        Settings.read(environment)


def run(*arguments, **environment):
    command = [sys.executable, "-c", "import sys; from where_to_eat.entrypoints.jobs import main; sys.exit(main())"]
    return subprocess.run([*command, *arguments], env=environment, capture_output=True, text=True, timeout=60)


def test_command_line(world):
    result = run("read-menus", "--city", "Atlantis", DATABASE_URL=world.database)
    assert (result.returncode, result.stderr) == (2, "We don't have the city Atlantis\n")
    result = run("read-menus", DATABASE_URL=world.database, AI_API_KEY="x")
    assert (result.returncode, result.stdout) == (0, "nothing to read\n"), result.stderr
    result = run("read-menus", DATABASE_URL=world.database)
    assert result.returncode == 1 and "AI_API_KEY must be set" in result.stderr


def test_failures_have_an_exit_code(world):
    world.add()
    world.web.pages = {"/": "<p>Soup 1,00</p>"}
    world.ai.broken_by = "Soup"
    assert world.run_job("read-menus") == 1


def test_import(world, capsys):
    world.overture.places = [("Cafe A", 39.4)]
    assert world.run_job("import-places") == 0
    assert capsys.readouterr().out == "overture: 1 new, 0 merged, 0 known, 0 new website, 0 deleted\n"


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
