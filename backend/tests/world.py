import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from uuid import uuid7

import psycopg
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from tests.fakes import FakeAi, FakeClock, FakeWeb
from where_to_eat.adapters.overture import SOURCE, read_places
from where_to_eat.domain.dish import Dish
from where_to_eat.domain.geography import Address, Coordinates
from where_to_eat.domain.menu import READER_VERSION, Menu
from where_to_eat.domain.restaurant import Checking, New, Restaurant
from where_to_eat.entrypoints.application import Application
from where_to_eat.entrypoints.http import create_api
from where_to_eat.entrypoints.settings import Settings

MIGRATIONS = Path(__file__).parent.parent / "migrations"


class World:
    def __init__(self, database, folder):
        self.database, self.folder = database, folder
        self.web, self.ai, self.clock = FakeWeb(), FakeAi(), FakeClock()
        self.app = self.pod()
        self.api = TestClient(create_api(self.app))

    def pod(self):
        """One more application on the same database and the same outside world."""
        settings = Settings.read({"DATABASE_URL": self.database, "AI_API_KEY": "x", "MAX_WORKERS": "1"})
        return Application(
            settings, websites=self.web, resolve=lambda host: ["93.184.216.34"], ai=self.ai, clock=self.clock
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
        restaurant = replace(self.get(key), status=Checking(self.clock()))
        self.app.restaurants.save(restaurant.finish_check([menu], [], set()), New())
        return key

    def get(self, key):
        return self.app.restaurants.get(key)

    def state(self, key):
        """Of a failed one, the reason."""
        return self.sql("SELECT coalesce(state_reason, state) AS state FROM restaurants WHERE id = %s", key)[0]["state"]

    def dishes(self, key):
        return [dish.name for menu in self.get(key).menus for dish in menu.dishes]

    def urls(self, key):
        return [menu.url.removeprefix("https://a.example") for menu in self.get(key).menus]

    def check(self, key):
        return self.app.check_menus(key, self.get(key).status).outcome.name

    def read_menus(self, city="Valencia", limit=None):
        """The printed lines, and the totals."""
        lines = []
        totals = self.app.read_menus(lines.append, city and self.city(city), limit)
        return lines, dict(totals.by_result)

    def import_places(self, *rows, corrections=None, source=SOURCE):
        """(name, lat) and more: websites, kind, town, status. The ID is "o1", "o2"..."""
        file, ours = self.folder / "overture.db", self.folder / "ours.csv"
        file.unlink(missing_ok=True)
        with closing(sqlite3.connect(file)) as conn, conn:
            conn.execute("CREATE TABLE places (id, name, city, address, lat, lng, websites, status, hierarchy)")
            for number, (name, lat, *rest) in enumerate(rows, 1):
                more = dict(zip(("websites", "kind", "town", "status"), rest, strict=False))
                address = {"street": "Overture street", "postcode": "46001", "country": "ES"}
                values = (
                    f"o{number}",
                    name,
                    "Valencia",
                    json.dumps(address | {"city": more.get("town", "Valencia")}),
                    lat,
                    -0.3,
                    json.dumps(more.get("websites", [])),
                    more.get("status"),
                    json.dumps(["food_and_drink", more.get("kind", "restaurant")]),
                )
                conn.execute("INSERT INTO places VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
        ours.write_text(
            "overture_id,website,note\n" + "".join(f"{k},{v or ''},\n" for k, v in (corrections or {}).items())
        )
        return self.app.import_places(source, read_places(file, ours))

    def named(self, name):
        [row] = self.sql("SELECT id FROM restaurants WHERE name = %s", name)
        return row["id"]
