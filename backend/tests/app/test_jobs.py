import json
import subprocess
import sys

import pytest

from where_to_eat.adapters.overture_download import is_wanted
from where_to_eat.entrypoints import jobs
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
    world.import_places(("Cafe A", 39.4))
    result = run("import-overture", str(world.folder / "overture.db"), DATABASE_URL=world.database)
    assert result.stdout == "0 new, 0 merged, 1 known, 0 new website, 0 removed\n", result.stderr


def test_failures_have_an_exit_code(world):
    world.add()
    world.web.pages = {"/": "<p>Soup 1,00</p>"}
    world.ai.broken_by = "Soup"
    assert jobs.run(jobs.parser().parse_args(["read-menus"]), world.app) == 1


def test_which_overture_places_are_downloaded():
    place = {
        "taxonomy": {"hierarchy": ["food_and_drink", "restaurant"]},
        "confidence": 0.96,
        "operating_status": None,
        "names": {"primary": "A"},
    }
    assert is_wanted(place)
    for change in (
        {"confidence": 0.95},
        {"confidence": None},
        {"taxonomy": None},
        {"taxonomy": {"hierarchy": ["shopping", "food_and_beverage_store", "grocery_store"]}},
        {"operating_status": "permanently_closed"},
        {"names": None},
    ):
        assert not is_wanted(place | change), json.dumps(change)
