import threading
from pathlib import Path
from uuid import uuid7

import psycopg
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from tests.fakes import FakeAi, FakeClock, FakeOverture, FakeWeb, StopWhenIdle
from where_to_eat.adapters.overture import read_places
from where_to_eat.domain.dish import Dish
from where_to_eat.domain.geography import Address, Coordinates
from where_to_eat.domain.menu import READER_VERSION, Menu
from where_to_eat.domain.restaurant import Restaurant
from where_to_eat.entrypoints.application import Application
from where_to_eat.entrypoints.http import create_api
from where_to_eat.entrypoints.settings import Settings

MIGRATIONS = Path(__file__).parent.parent / "migrations"


class World:
    def __init__(self, database, folder):
        self.database, self.folder = database, folder
        self.web, self.ai, self.clock = FakeWeb(), FakeAi(), FakeClock()
        self.overture = FakeOverture()
        self.missing = folder / "missing.csv"
        self.missing.write_text("id,name,lat,lng,street,postcode,website,note\n")
        self.app = self.pod()
        self.api = TestClient(create_api(self.app))

    def pod(self):
        """One more application on the same database and the same outside world."""
        settings = Settings.read({"DATABASE_URL": self.database, "AI_API_KEY": "x", "MAX_WORKERS": "1"})
        return Application(
            settings,
            websites=self.web,
            resolve=lambda host: ["93.184.216.34"],
            ai=self.ai,
            overture=lambda: read_places(self.overture, missing=self.missing),
            clock=self.clock,
        )

    def close(self):
        self.api.close()
        self.app.close()

    def ask(self, dish="soup", city="Valencia"):
        return self.api.post("/discover", json={"dish": dish, "city": city})

    def discover(self, dish="soup", city="Valencia"):
        response = self.ask(dish, city)
        assert response.status_code == 200, response.text
        return response.json()

    def sql(self, query, *values):
        with psycopg.connect(self.database, row_factory=dict_row) as conn:
            cursor = conn.execute(query, values or None)
            return cursor.fetchall() if cursor.description else []

    def city(self, name="Valencia"):
        return self.app.cities.find(name)

    def add(self, name="Cafe A", *, website="https://a.example/", at=(39.4, -0.3), city="Valencia", street=None):
        restaurant = Restaurant(
            id=uuid7(),
            name=name,
            city=self.city(city),
            location=Coordinates(*at),
            address=Address(street=street, city=city) if street else None,
            website=website,
        )
        self.app.restaurants.add(restaurant)
        self.sql(
            "INSERT INTO listings VALUES ('test', %s, %s, now(), now(), '{restaurant}')",
            str(restaurant.id),
            restaurant.id,
        )
        return restaurant.id

    def add_with_menu(self, name, *dishes, url="https://saved.example/carta", version=READER_VERSION, **more):
        """A menu that was read just now. A dish is its name, or a Dish."""
        key = self.add(name, **more)
        dishes = tuple(Dish(dish, dish) if isinstance(dish, str) else dish for dish in dishes)
        menu = Menu(uuid7(), url, f"saved {key}", dishes, version)
        self.app.restaurants.save(self.get(key).start_check(self.clock()).finish_check([menu], [], {}))
        return key

    def get(self, key):
        return self.app.restaurants.get(key)

    def checked(self, key):
        """How the last check is going or has ended. Of a failed one, the reason. None: never checked."""
        rows = self.sql("SELECT coalesce(reason, state) AS result FROM menu_checks WHERE restaurant_id = %s", key)
        return rows[0]["result"] if rows else None

    def waiting(self):
        """How many wait for a lock in the database."""
        return self.sql("SELECT count(*) AS n FROM pg_locks WHERE NOT granted")[0]["n"]

    def dishes(self, key):
        return [dish.name for menu in self.get(key).menus for dish in menu.dishes]

    def urls(self, key):
        return [menu.url.removeprefix("https://a.example") for menu in self.get(key).menus]

    def check(self, key):
        return self.app.check_restaurant(key, self.get(key).version).outcome.name

    def read_menus(self, limit=None):
        """The logged lines, and the totals."""
        lines = []
        totals = self.app.read_menus(self.app.read_menus.due()[:limit], lines.append, threading.Event())
        return lines, dict(totals.by_result)

    def work(self):
        """Until nothing is due."""
        self.app.work(StopWhenIdle())

    def import_places(self, *places, wrong=None, source="overture"):
        """See FakeOverture. `wrong`: the wrong website by ID, None to leave the place out."""
        self.overture.places = places
        ours = self.folder / "ours.csv"
        lines = [f"{key},{website or ''},\n" for key, website in (wrong or {}).items()]
        ours.write_text("overture_id,wrong_website,note\n" + "".join(lines))
        return self.app.import_places(source, read_places(self.overture, ours, self.missing))

    def named(self, name):
        [row] = self.sql("SELECT id FROM restaurants WHERE name = %s", name)
        return row["id"]
