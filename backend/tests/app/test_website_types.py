import json
from pathlib import Path

SCHEMA = Path(__file__).parents[3] / "frontend/openapi.json"


def test_website_knows_the_current_api(world):
    """The website's types are made from this file, so a change of the API that breaks the website fails its build."""
    before = SCHEMA.read_text()
    now = json.dumps(world.api.get("/openapi.json").json(), indent=2) + "\n"
    SCHEMA.write_text(now)
    assert now == before, "The API has changed. frontend/openapi.json is updated now: run `npm run types` in frontend/"
