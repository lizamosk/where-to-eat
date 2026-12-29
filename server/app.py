import os
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from queue import Empty, SimpleQueue
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import click
import httpx
from dotenv import load_dotenv
from flask import Flask, abort, request
from psycopg.sql import SQL
from psycopg.types.json import Jsonb
from pydantic_ai.exceptions import AgentRunError, UserError
from werkzeug.exceptions import HTTPException

import maps
import menus
import overture
import restaurants
import states
from db import LimitReached, create_tables, move_data, pool, sql
from restaurants import City
from states import SEARCH_SECONDS

load_dotenv()
app = Flask(__name__)
app.json.ensure_ascii = False  # type: ignore[attr-defined]
app.config["MAX_CONTENT_LENGTH"] = 2_000_000
WEB_SEARCHES = int(os.environ.get("WEB_SEARCHES", "2"))  # per search, 0.7 cents each
MAX_WORKERS = max(1, int(os.environ.get("MAX_WORKERS", "10")))
SEARCH_AGE = timedelta(days=7)
MAYBE = 30
ENOUGH_PLACES = 5  # saved places with a real match: then we don't ask Google
REAL = ("exact", "similar")
USABLE = "(state = 'done' AND expires_at > now() OR state = 'searching')"  # answers a new request
GOOGLED = f"({USABLE} AND (state = 'searching' OR answer->>'total' IS NOT NULL))"  # when the user wants more places
CHECK_ERRORS = (httpx.HTTPError, LimitReached, AgentRunError, UserError)


@app.cli.command("init-db")
def init_db() -> None:
    """Creates the tables in an empty database: flask init-db"""
    create_tables()


@app.cli.command("move-data")
def move_old_data() -> None:
    """Moves the data of December 2026 to the new tables, once: flask move-data"""
    move_data()


@app.cli.command("import-overture")
def import_overture() -> None:
    """Copies the restaurants from server/overture.db, without their menus: flask import-overture"""
    counts = restaurants.import_overture()
    print(", ".join(f"{counts[kind]} {kind}" for kind in ("new", "merged", "known", "new website", "removed")))


@app.cli.command("merge")
@click.argument("google_id")
@click.argument("overture_id")
def merge(google_id: str, overture_id: str) -> None:
    """Makes one restaurant of two that are the same place: flask merge GOOGLE_ID OVERTURE_ID"""
    one, other = restaurants.known_as("google", google_id), restaurants.known_as("overture", overture_id)
    if not one or not other:
        raise click.ClickException("We don't have both of them")
    if one["id"] == other["id"]:
        print("Already one restaurant")
    elif restaurants.merge(one, other):
        print(f"{one['name']} + {other['name']}: one restaurant now")
    else:
        raise click.ClickException("Not merged: the first has coordinates, or a check of their menus runs now")


@app.before_request
def need_keys() -> None:
    if request.endpoint == "cities":
        return
    for key in ("GOOGLE_MAPS_API_KEY", "AI_API_KEY"):
        if not os.environ.get(key):
            abort(500, f"Add {key} to .env and restart the app")


@app.errorhandler(HTTPException)
def http_error(error: HTTPException) -> tuple[dict[str, Any], int]:
    return {"error": error.description}, error.code or 500


@app.errorhandler(LimitReached)
def limit_error(error: LimitReached) -> tuple[dict[str, Any], int]:
    return {"error": str(error)}, 429


@app.errorhandler(httpx.HTTPError)
@app.errorhandler(AgentRunError)
def service_error(error: Exception) -> tuple[dict[str, Any], int]:
    return {"error": explain(error)}, 502


def explain(error: Exception) -> str:
    if isinstance(error, httpx.HTTPStatusError):
        return f"Google answered {error.response.status_code}: {error.response.text[:300]}"
    return str(error) or type(error).__name__


def plain(text: str) -> str:
    return " ".join(text.replace("\0", "").lower().split())  # Postgres can't save \0


def check_dish(dish: Any) -> str:
    if not isinstance(dish, str) or not dish.strip() or len(dish) > 100:
        abort(400, "dish is required, up to 100 letters")
    return plain(dish)


def understand(dish: str) -> menus.Query:
    try:
        return menus.understand(dish)
    except ValueError as error:
        abort(400, str(error))


def in_parallel(check: Callable[[Any], Any], items: list[Any]) -> list[Any]:
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        return list(pool.map(check, items))


def load_search(city_id: Any, dish: str, min_rating: float, usable: str) -> dict[str, Any] | None:
    """A finished or running search for this dish name, or for these typed words."""
    rows = sql(
        f"SELECT * FROM searches WHERE city_id = %s AND min_rating = %s::real "
        f"AND (dish = %s OR words ? %s) AND {usable} ORDER BY dish = %s DESC LIMIT 1",
        city_id,
        min_rating,
        dish,
        dish,
        dish,
    )
    return rows[0] if rows else None


def add_search(
    city_id: Any, dish: str, typed: str, min_rating: float, answer: dict[str, Any], usable: str
) -> tuple[dict[str, Any], bool]:
    """A new row, or the one that a parallel request made just now (then False)."""
    sql("DELETE FROM searches WHERE coalesce(expires_at, created_at) <= now() - %s", SEARCH_AGE)
    same = "city_id = %s AND dish = %s AND min_rating = %s::real"
    while True:
        with pool().connection() as conn:  # one transaction
            # A new row, not an update: a new id, and created_at is the start of this search
            conn.execute(f"DELETE FROM searches WHERE {same} AND NOT {usable}", [city_id, dish, min_rating])
            row = conn.execute(
                "INSERT INTO searches (city_id, dish, words, min_rating, answer) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (city_id, dish, min_rating) DO NOTHING RETURNING *",
                [city_id, dish, Jsonb([typed]), min_rating, Jsonb(answer)],
            ).fetchone()
        if row:
            return row, True
        if rows := sql(f"SELECT * FROM searches WHERE {same}", city_id, dish, min_rating):
            return rows[0], False


def add_words(row: dict[str, Any], typed: str) -> None:
    """Next time these words need no AI. Not updated_at: only the running search changes it, see states.py."""
    sql(
        "UPDATE searches SET words = words || to_jsonb(%s::text) WHERE id = %s AND NOT words ? %s",
        typed,
        row["id"],
        typed,
    )


def reply(row: dict[str, Any]) -> dict[str, Any]:
    answer: dict[str, Any] = row["answer"]
    return {"id": str(row["id"]), "state": row["state"]} | answer | {"error": row["error"]}


def menu_info(menu: menus.Menu) -> dict[str, Any] | None:
    return {key: menu[key] for key in ("url", "found_by")} if menu["dishes"] else None


def count_real(answer: dict[str, Any]) -> int:
    """Places with a real match."""
    return sum(any(dish["match"] in REAL for dish in place["dishes"]) for place in answer["places"])


# --- Find new places --------------------------------------------------------


@app.get("/cities")
def cities() -> list[City]:
    return restaurants.cities()


@app.post("/discover")
def discover() -> tuple[dict[str, Any], int]:
    body = request.get_json()
    if not isinstance(body, dict):
        body = {}  # the check of the city answers
    city, min_rating = body.get("city"), body.get("min_rating", 0)
    if not isinstance(city, str) or not city.strip() or len(city) > 100:
        abort(400, "city is required, up to 100 letters")
    if isinstance(min_rating, bool) or not isinstance(min_rating, int | float) or not 0 <= min_rating <= 5:
        abort(400, "min_rating must be a number from 0 to 5")
    dish = check_dish(body.get("dish"))
    known_city = restaurants.find_city(plain(city))
    if not known_city:
        abort(400, "We don't know this city. GET /cities has the list")
    states.fail_stuck()
    return start_search(known_city, dish, min_rating, more=body.get("more") is True)


@app.get("/discover/<uuid:search_id>")
def progress(search_id: UUID) -> dict[str, Any]:
    states.fail_stuck()
    rows = sql("SELECT * FROM searches WHERE id = %s", search_id)
    if not rows:
        abort(404, "No such search")
    return reply(rows[0])


def start_search(city: City, dish: str, min_rating: float, more: bool) -> tuple[dict[str, Any], int]:
    """The saved or running search, or a new one. `more`: only with Google's places."""
    usable = GOOGLED if more else USABLE
    if row := load_search(city["id"], dish, min_rating, usable):
        return reuse(row)
    query = understand(dish)
    standard = plain(query.standard_name.replace("-", " ")) or dish
    if row := load_search(city["id"], standard, min_rating, usable):
        add_words(row, dish)
        return reuse(row)

    search = Search(city, dish, min_rating, query)
    row, new = add_search(city["id"], standard, dish, min_rating, search.answer, usable)
    if not new:
        add_words(row, dish)
        return reuse(row)
    search.row = row
    if not more and count_real(search.answer) >= ENOUGH_PLACES:
        search.end("done", keep=True)
        return reply(search.row), 200
    # A daemon thread: a stopped server does not wait for it
    threading.Thread(target=search.run, name=f"search {row['id']}", daemon=True).start()
    return reply(row), 202


def reuse(row: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Answer with a search that we did not start."""
    return reply(row), 202 if row["state"] == "searching" else 200


class Search:
    """One search that runs in the background. `lock`: one writer of its `row` at a time."""

    row: dict[str, Any]

    def __init__(self, city: City, dish: str, min_rating: float, query: menus.Query) -> None:
        self.city, self.dish, self.min_rating, self.query = city, dish, min_rating, query
        self.lock = threading.Lock()
        self.web_searches = threading.Semaphore(WEB_SEARCHES)  # never released
        self.places: list[menus.Place] | None = None  # from Google, None: no answer yet
        self.checked: dict[int, menus.Place | None] = {}  # None: the rating is too low
        self.google: dict[str, Any] = {"summary": None, "sources": []}
        self.crash: Exception | None = None
        self.closed = False  # the row is final, slow places don't change it
        self.maybe = [] if min_rating else maybe_places(city["id"], query)
        # Once per search. We don't know the rating of saved places
        self.saved = [] if min_rating else menus.search(query, city["id"])
        self.answer = self.build()

    def build(self) -> dict[str, Any]:
        """The answer so far, with a new search in the database."""
        checked = [place for _, place in sorted(self.checked.items()) if place]
        places = matching_places(self.saved, self.query, checked)
        return {
            "checked": len(self.checked),
            "total": None if self.places is None else len(self.places),
            "places": places,
            "similar": self.query.similar[:5],
            "google": self.google,
            "maybe": [other for other in self.maybe if not any(same_place(other, place) for place in places)][:MAYBE],
        }

    def write(self) -> None:
        self.answer = self.build()
        rows = sql(
            "UPDATE searches SET answer = %s, updated_at = clock_timestamp() "
            "WHERE id = %s AND state = 'searching' AND updated_at = %s RETURNING *",
            Jsonb(self.answer),
            self.row["id"],
            self.row["updated_at"],
        )
        self.row = rows[0] if rows else self.row

    def run(self) -> None:
        try:
            self.find()
        except Exception:  # whatever it is, the row must not say "searching" forever
            app.logger.exception("search %s failed", self.row["id"])
            try:
                with self.lock:
                    self.end("failed", error="The search failed. Please search again.")
            except Exception:
                app.logger.exception("search %s: can't save the failure", self.row["id"])

    def find(self) -> None:
        """Google's places, all at the same time. The row grows with each one."""
        deadline = time.monotonic() + SEARCH_SECONDS
        try:
            summary, sources, places = ask_google(self.city, self.dish, self.query, self.min_rating)
        except CHECK_ERRORS as error:
            app.logger.warning("search %s: Google failed: %s", self.row["id"], explain(error))
            with self.lock:
                self.answer = self.build()
                if self.answer["places"]:  # ours are still good
                    self.end("done")
                else:
                    self.end("failed", error=explain(error))
            return
        with self.lock:
            self.places = places
            if not self.query.diet:  # Google's text can offer food that does not fit the diet
                self.google = {"summary": summary, "sources": sources}
            self.write()

        todo: SimpleQueue[tuple[int, menus.Place]] = SimpleQueue()
        for item in enumerate(places):
            todo.put(item)
        workers = [
            threading.Thread(target=self.check_places, args=(todo,), name=f"place {self.row['id']}", daemon=True)
            for _ in range(min(MAX_WORKERS, len(places)))
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(max(0, deadline - time.monotonic()))
        with self.lock:
            if self.crash:
                raise self.crash
            late = len(self.checked) < len(places)
            failed = any(place and place.get("error") for place in self.checked.values())
            self.answer = self.build()
            self.end("done", keep=not (late or failed))  # with errors, we don't keep the answer

    def check_places(self, todo: "SimpleQueue[tuple[int, menus.Place]]") -> None:
        while True:
            try:
                number, place = todo.get_nowait()
            except Empty:
                return
            try:
                self.check_place(number, place)
            except Exception as error:
                app.logger.exception("%s: check failed", place["google_id"])
                self.crash = error

    def check_place(self, number: int, place: menus.Place) -> None:
        wanted = check_website(place)
        if wanted:
            menu = place["menu"]
            if not menu["dishes"] and not menu["web_searched"] and self.web_searches.acquire(blocking=False):
                check_web(place)
            add_address(place)
        with self.lock:
            self.checked[number] = wanted
            if not self.closed:
                self.write()

    def end(self, state: str, keep: bool = False, error: str | None = None) -> None:
        """The last write, with the lock held. `keep`: it answers new requests for a week. `error` is for the user."""
        self.closed = True
        ends = SQL("clock_timestamp() + {}").format(SEARCH_AGE if keep else timedelta(0))
        moved = states.move("searches", self.row, state, answer=Jsonb(self.answer), error=error, expires_at=ends)
        self.row = moved or self.row


def matching_places(saved: list[menus.Place], query: menus.Query, checked: list[menus.Place]) -> list[dict[str, Any]]:
    """Saved places and the checked places from Google together, best match first."""
    rows = {row["id"]: row for row in saved}
    if checked:  # their menus can be new
        ids = [place["restaurant"]["id"] for place in checked if place["restaurant"]]
        rows = {key: row for key, row in rows.items() if key not in ids}
        rows |= {row["id"]: row for row in menus.search(query, ids=ids)}
    if any(dish["match"] in REAL for row in rows.values() for dish in row["dishes"]):  # then drop the weak ones
        for key, row in rows.items():  # a new row, `saved` is used again
            dishes = [dish for dish in row["dishes"] if dish["match"] not in ("near", "partial")]
            rows[key] = row | {"dishes": dishes}

    places = {key: saved_place(row) for key, row in rows.items() if row["dishes"]}
    for place in checked:
        restaurant = place["restaurant"]
        key = restaurant["id"] if restaurant else place["google_id"]
        ours = places.get(key, {})  # our data wins, Google's is for what we don't have
        ours = {field: ours[field] for field in ("name", "address", "location", "maps_url") if ours.get(field)}
        places[key] = place | ours | {"dishes": rows[key]["dishes"] if key in rows else []}
    results = [
        {"id": str(key)}
        | {key: place.get(key) for key in ("name", "address", "location", "maps_url", "dishes")}
        | {"rating": place["menu"].get("rating"), "menu": menu_info(place["menu"]), "error": place.get("error")}
        for key, place in places.items()
    ]

    def best(place: dict[str, Any]) -> tuple[int, bool]:
        dishes = place["dishes"]
        return menus.MATCHES.index(dishes[0]["match"]) if dishes else len(menus.MATCHES), place["menu"] is None

    return sorted(results, key=best)


def maps_link(query: str, **more: str) -> str:
    return "https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": query} | more)


def maybe_places(city_id: Any, query: menus.Query) -> list[dict[str, Any]]:
    """Places with the food in their name, whose menu we don't have."""
    main = [group for group in query.groups if query.main in group]
    # "acai bowl": the name must say acai, a bowl can be anything
    groups = [group for group in query.groups if group not in main] or main
    have = [
        {"name": row["name"], "location": location_of(row)}
        for row in sql(
            "SELECT name, lat, lng FROM restaurants r WHERE city_id = %s "
            "AND EXISTS (SELECT 1 FROM menus m WHERE m.restaurant_id = r.id)",
            city_id,
        )
    ]
    places = []
    for row in restaurants.named(city_id, groups + query.diet):
        address = short_address(row["address"])
        search = ", ".join(part for part in (row["name"], address) if part)
        place = {
            "name": row["name"],
            "address": address,
            "location": location_of(row),
            "maps_url": maps_link(search),
        }
        if not any(same_place(place, other) for other in have):
            places.append(place)
    return places


def same_place(one: dict[str, Any], other: dict[str, Any]) -> bool:
    """The same name next to each other."""
    a, b = one["location"], other["location"]
    if a and b and any(abs(a[key] - b[key]) > restaurants.NEAR for key in a):
        return False
    return overture.is_same(one["name"], other["name"], exact=not (a and b))


def location_of(row: dict[str, Any]) -> dict[str, float] | None:
    return None if row["lat"] is None else {"latitude": row["lat"], "longitude": row["lng"]}


def short_address(address: dict[str, str] | None) -> str | None:
    return ", ".join(part for part in ((address or {}).get("street"), (address or {}).get("city")) if part) or None


def saved_place(row: dict[str, Any]) -> menus.Place:
    """A place from menus.search()."""
    address = short_address(row["address"])
    if row["google_id"]:
        maps_url = maps_link(row["restaurant"], query_place_id=row["google_id"])
    else:
        maps_url = maps_link(", ".join(part for part in (row["restaurant"], address) if part))
    return {
        "name": row["restaurant"],
        "address": address,
        "location": location_of(row),
        "maps_url": maps_url,
        "menu": {key: row[key] for key in ("url", "found_by", "dishes")},
        "dishes": row["dishes"],
    }


def link(place: menus.Place) -> None:
    place["restaurant"] = restaurants.link(place["google_id"], place["name"], place["city"]["id"], place["location"])


def ask_google(
    city: City, dish: str, query: menus.Query, min_rating: float
) -> tuple[str | None, list[dict[str, Any]], list[menus.Place]]:
    """Google's summary, its sources, and up to 10 places."""
    answer = maps.search_places(
        f"Find places in {menus.city_name(city)} where I can order {dish}, or similar: "
        f"{', '.join(query.similar[:5])}. Tell the matching dishes, their ingredients and prices."
    )
    places = [
        {
            "google_id": place["id"],
            "name": place.get("attribution", {}).get("title", "").removesuffix(" - Google Maps"),
            "city": city,
            "min_rating": min_rating,
            "location": place.get("location"),
            "maps_url": place.get("googleMapsLinks", {}).get("placeUrl"),
        }
        for place in answer.get("places", [])
    ]
    in_parallel(link, places)
    # All places in Google's order, because [0] in the summary means the first one.
    sources = [{"name": place["name"], "maps_url": place["maps_url"]} for place in places]
    return answer.get("summary"), sources, places


def check_website(place: menus.Place) -> menus.Place | None:
    """None means the rating is too low."""
    if place["restaurant"]:
        place["restaurant"] = restaurants.settled(restaurants.get(place["restaurant"]["id"]))
    place["menu"] = menus.load(place["restaurant"])
    if not menus.is_fresh(place["restaurant"]):
        try:
            place["menu"] = menus.update(place, menus.from_website)
        except menus.LowRating:
            return None
        except CHECK_ERRORS as error:
            place["error"] = explain(error)
    return place


def add_address(place: menus.Place) -> None:
    if "address" not in place:
        try:
            ours = short_address(place["restaurant"]["address"]) if place["restaurant"] else None
            place["address"] = ours or maps.address(place["google_id"])
        except CHECK_ERRORS as error:  # not important enough to lose the search: the Maps link still works
            app.logger.warning("%s: no address: %s", place["name"], explain(error))
            place["address"] = None


def check_web(place: menus.Place) -> None:
    try:
        place["menu"] = place["menu"] | menus.update(place, menus.from_web_search)
        if place["menu"]["dishes"]:  # Google did not answer or its limit is used, but we have the menu
            place.pop("error", None)
    except CHECK_ERRORS as error:
        place["error"] = explain(error)


# --- Read saved menus again --------------------------------------------------


def place_of(row: restaurants.Restaurant, city: City, google_id: str | None = None) -> menus.Place:
    """Without the Google ID a check never asks Google."""
    return {"restaurant": row, "google_id": google_id, "name": row["name"], "city": city}


def outdated_menus() -> list[menus.Place]:
    """Restaurants with a menu that is old, or read by an earlier version."""
    states.fail_stuck()
    rows = sql(
        "SELECT r.*, to_jsonb(c) AS city, (SELECT min(source_id) FROM restaurant_sources s "
        "WHERE s.restaurant_id = r.id AND s.source = 'google') AS google_id "
        "FROM restaurants r JOIN cities c ON c.id = r.city_id WHERE r.state <> 'checking' AND EXISTS "
        "(SELECT 1 FROM menus m WHERE m.restaurant_id = r.id "
        "AND (m.attributes->>'version' IS DISTINCT FROM %s OR r.checked_at < %s)) ORDER BY r.id",
        str(menus.MENU_VERSION),
        datetime.now(UTC) - menus.MENU_AGE,
    )
    return [place_of(row, row["city"], row["google_id"]) for row in rows]


def refresh_one(place: menus.Place) -> tuple[str, str]:
    """The result, and a line to print. Never the paid web search."""
    try:
        menu = menus.update(place, menus.from_website)
    except Exception as error:  # whatever it is, the other restaurants go on
        app.logger.debug("%s", place["name"], exc_info=True)
        return "failed", f"{place['name']}: error: {explain(error)}"
    if menu["result"] == "failed":
        return "failed", f"{place['name']}: error: can't read the menu, the old dishes stay"
    return menu["result"], f"{place['name']}: {len(menu['dishes'])} dishes"


def unread_places(city: City, limit: int | None) -> list[menus.Place]:
    """Restaurants from Overture with a website that are new, or whose last check failed. Those without a menu again
    after 90 days, or when we find menus in a better way, then also those with a tiny menu. Not the kinds that we skip.
    """
    states.fail_stuck()
    ids = [place["id"] for place in overture.read() if overture.is_worth_reading(place)]
    rows = sql(
        "SELECT r.* FROM restaurants r WHERE city_id = %s AND website IS NOT NULL "
        "AND (state IN ('new', 'failed', 'unreachable') OR (state IN ('no_menu', 'blocked', 'website_gone') "
        "AND (coalesce((attributes->>'check_version')::int, 1) < %s OR checked_at < %s)) "
        "OR (state = 'ready' AND coalesce((attributes->>'check_version')::int, 1) < %s "
        "AND (SELECT count(*) FROM menus m JOIN dishes d ON d.menu_id = m.id WHERE m.restaurant_id = r.id) < %s)) "
        "AND EXISTS (SELECT 1 FROM restaurant_sources s WHERE s.restaurant_id = r.id AND source = 'overture' "
        "AND source_id = ANY(%s)) ORDER BY state <> 'new', checked_at, id LIMIT %s",  # new ones first
        city["id"],
        menus.CHECK_VERSION,
        datetime.now(UTC) - menus.MENU_AGE,
        menus.CHECK_VERSION,
        menus.FEW_DISHES,
        ids,
        limit,
    )
    return [place_of(row, city) for row in rows]


@app.cli.command("read-menus")
@click.argument("city_name")
@click.option("--limit", type=int, help="At most this many restaurants")
def read_menus(city_name: str, limit: int | None) -> None:
    """Reads the menus of new restaurants: flask read-menus Valencia --limit 20"""
    city = restaurants.find_city(city_name)
    if not city:
        raise click.ClickException(f"We don't have the city {city_name}")
    limit_used = threading.Event()

    def read(place: menus.Place) -> str:
        if limit_used.is_set():
            return "not read"
        try:
            menu = menus.update(place, menus.from_website)
        except Exception as error:  # whatever it is, the other restaurants go on
            if isinstance(error, LimitReached):  # of the AI: the others would fail too
                limit_used.set()
            print(f"{place['name']}: error: {explain(error)}", flush=True)
            return "failed"
        state: str = place["restaurant"]["state"]
        lines = {
            "ready": f"{len(menu['dishes'])} dishes",
            "unreachable": "the website is down, run this again later",
            "website_gone": "the website does not exist any more",
        }
        print(f"{place['name']}: {lines.get(state, state)}", flush=True)
        return state

    counts = Counter(in_parallel(read, unread_places(city, limit)))
    sql("DELETE FROM searches WHERE state <> 'searching'")  # saved answers don't have the new dishes
    print(", ".join(f"{count} {state}" for state, count in counts.most_common()) or "nothing to read")


@app.cli.command("refresh")
def refresh() -> None:
    """Reads old menus again: flask refresh"""
    results = in_parallel(refresh_one, outdated_menus())
    for _, line in results:
        print(line)
    sql("DELETE FROM searches WHERE state <> 'searching'")  # saved answers can have the old dishes
    counts = [result for result, _ in results]
    print(", ".join(f"{counts.count(result)} {result}" for result in ("read", "unchanged", "failed")))
