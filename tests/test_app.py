import io
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from psycopg.types.json import Jsonb
from pydantic_ai.exceptions import ModelHTTPError

import app as main
import db
import maps
import menus
import restaurants
import states
from db import LimitReached
from helpers import (
    add_restaurant,
    check,
    city,
    finish,
    load,
    long_ago,
    overture_file,
    place,
    restaurant,
    save_menu,
    set_version,
    until,
)

MENU = "<p>Ensalada de pollo 11,50 €</p><p>Pizza Margarita 9 €</p>"
DISHES = [
    menus.Dish(
        name="Chicken salad",
        name_original="Ensalada de pollo",
        ingredients=[],
        price=11.5,
        currency="EUR",
        allergens=["milk", "eggs", "milk"],
        diets=[],
    ),
    menus.Dish(
        name="Margherita pizza",
        name_original="Pizza Margarita",
        ingredients=[],
        price=8,
        allergens=["gluten"],
        diets=["vegetarian"],
    ),  # wrong price
    menus.Dish(name="Invented soup", name_original="Sopa inventada", ingredients=[], price=9, allergens=[], diets=[]),
]
QUERY = menus.Query(
    groups=[["chicken"], ["salad", "bowl"]],
    main="salad",
    wider=[],
    diet=[],
    similar=["chicken bowl"],
    standard_name="",
)


def query_for(groups, main="", wider=(), diet=()):
    return menus.Query(groups=groups, main=main, wider=wider, diet=diet, similar=[], standard_name="")


def search_in(google_id, query):
    return menus.search(query, ids=[restaurant(google_id)["id"]])


def found(groups, *dishes, **query):
    """The dishes that a search finds on one menu."""
    db.sql("DELETE FROM restaurants")
    save_menu("X", *dishes)
    places = search_in("X", query_for(groups, **query))
    return places[0]["dishes"] if places else []


@pytest.fixture
def world(monkeypatch):
    """Fake Google, fake websites and fake AI. No real requests."""
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "x")
    monkeypatch.setenv("AI_API_KEY", "x")
    menus.understand.cache_clear()
    fake = SimpleNamespace(menu=MENU, read=0, web_searches=0, lookups=0, lookup_status=200)
    fake.searches = 0
    fake.addresses, fake.address_status = 0, 200
    for name, lng in (("A", -0.3), ("B", -0.31), ("C", -0.32), ("low", -0.3)):
        add_restaurant(name, lat=39.4, lng=lng)

    def google(request):
        url = str(request.url)
        if url == maps.SEARCH_URL:
            fake.searches += 1
            fake.question = json.loads(request.content)["textQuery"]
            places = [
                {
                    "id": i,
                    "attribution": {"title": f"Cafe {i} - Google Maps"},
                    "location": {"latitude": 39.4, "longitude": lng},
                }
                for i, lng in (("C", -0.32), ("B", -0.31), ("A", -0.3), ("low", -0.3))
            ]
            return httpx.Response(200, json={"summary": "Cafes [0]", "places": places})
        place = request.url.path.rsplit("/", 1)[-1]
        if request.headers["X-Goog-FieldMask"] == "shortFormattedAddress":
            fake.addresses += 1
            return httpx.Response(fake.address_status, json={"shortFormattedAddress": f"Street {place}"})
        fake.lookups += 1
        place = place[-1]
        site = {"websiteUri": "https://a.example/"} if place == "A" else {}
        return httpx.Response(
            fake.lookup_status,
            json=site | {"rating": 3.9 if place == "w" else 4.6, "shortFormattedAddress": f"Street {place}"},
        )

    def website(request):
        # No text on the home page: it is also read after a tiny menu like this one, but then without the AI
        page = fake.menu if request.url.path == "/carta" else "<a href='/carta'></a>"
        return httpx.Response(200, headers={"content-type": "text/html"}, text=page)

    def ai(agent, prompt):
        if agent is menus.understander:
            names = {"salad with chicken": "chicken salad", "chicken-salad": "Chicken-salad"}
            return QUERY.model_copy(deep=True, update={"standard_name": names.get(prompt, prompt)})
        if agent is menus.reader:
            fake.read += 1
            return menus.Dishes(dishes=DISHES)
        fake.web_searches += 1
        return "https://b.example/carta" if "Cafe B" in prompt else "null"

    monkeypatch.setattr(maps, "http", httpx.Client(transport=httpx.MockTransport(google)))
    monkeypatch.setattr(menus, "web", httpx.Client(transport=httpx.MockTransport(website), follow_redirects=True))
    monkeypatch.setattr(menus, "ask_ai", ai)
    fake.client = main.app.test_client()
    return fake


def post(world, **body):
    return world.client.post(
        "/discover", json={"city": "Valencia", "dish": "healthy chicken salad", "min_rating": 4.3} | body
    )


def search(world, **body):
    """The finished answer."""
    response = post(world, **body)
    if response.status_code != 202:
        return response
    finish()
    return get(world, response)


def get(world, response):
    return world.client.get(f"/discover/{response.json['id']}")


def hold(monkeypatch, owner, name, when=lambda *_: True):
    """Stops this function until the event is set."""
    event, real = threading.Event(), getattr(owner, name)

    def waiting(*args, **kwargs):
        if when(*args):
            event.wait(5)
        return real(*args, **kwargs)

    monkeypatch.setattr(owner, name, waiting)
    return event


def understood_as(monkeypatch, query):
    """The AI understands every search as this query."""
    ai = menus.ask_ai
    monkeypatch.setattr(menus, "ask_ai", lambda agent, p: query if agent is menus.understander else ai(agent, p))


def read_alone(url, old_hashes=()):
    """The menu at this address, for a place that we don't have yet."""
    return menus.read_menu(menus.download(url), old_hashes, {"restaurant": None, "city": city()})


def serve(monkeypatch, pages):
    """A website with these pages by their path."""

    def website(request):
        page = pages.get(request.url.path)
        return httpx.Response(200 if page else 404, headers={"content-type": "text/html"}, text=page or "")

    monkeypatch.setattr(menus, "web", httpx.Client(transport=httpx.MockTransport(website)))


def break_reading(monkeypatch):
    def broken(*_):
        raise ValueError("broken")

    monkeypatch.setattr(menus, "read_menu", broken)


def place_names(answer):
    return [place["name"] for place in answer["places"]]


def test_discover(world):
    places = search(world).json["places"]
    assert [p["name"] for p in places] == ["Cafe A", "Cafe B", "Cafe C"]  # "low" has rating 3.9
    cafe = places[0]
    assert (cafe["dishes"][0]["name"], cafe["dishes"][0]["price"]) == ("Chicken salad", 11.5)
    assert cafe["location"] == {"latitude": 39.4, "longitude": -0.3}
    assert cafe["menu"]["found_by"] == "website" and places[1]["menu"]["found_by"] == "web search"
    assert places[2]["menu"] is None
    saved = load("A")["dishes"]
    assert [(d["name"], d["price"]) for d in saved] == [("Chicken salad", 11.5), ("Margherita pizza", None)]

    read, lookups = world.read, world.lookups
    search(world, dish="chicken salad")  # another search, same places
    assert (world.read, world.web_searches) == (read, 2)  # saved menus are used again
    assert world.lookups == lookups + 1  # only for the low rating place


def test_rating_is_optional(world):
    body = {"city": "Valencia", "dish": "chicken salad"}
    first = world.client.post("/discover", json=body)
    finish()
    assert "Cafe low" in place_names(get(world, first).json)
    assert "rated" not in world.question


def test_only_the_main_food_matches(world, monkeypatch):
    query = QUERY.model_copy(update={"groups": [["berry"], ["salad"]]})
    understood_as(monkeypatch, query)
    places = search(world, dish="berry salad").json["places"]
    assert [[(d["name"], d["match"]) for d in p["dishes"]] for p in places[:2]] == [[("Chicken salad", "partial")]] * 2
    for change in ({"main": ""}, {"main": "soup"}, {"diet": [["vegan"]]}):
        assert search_in("A", query.model_copy(update=change)) == []


def test_location_is_left_to_the_website(world):
    place = search(world, lat="ignored", lng=999).json["places"][0]
    assert place["location"] == {"latitude": 39.4, "longitude": -0.3} and "distance_m" not in place


def test_address(world):
    first = search(world).json
    assert {p["name"]: p["address"] for p in first["places"]}["Cafe A"] == "Street A"
    assert world.addresses == 0  # came together with the website
    assert [s["name"] for s in first["google"]["sources"]] == ["Cafe C", "Cafe B", "Cafe A", "Cafe low"]
    again = search(world, dish="chicken salad").json  # menus are saved, addresses are not
    assert world.addresses == 3 and all(p["address"] for p in again["places"])
    world.address_status = 403
    places = search(world, dish="chicken bowl").json["places"]
    assert {(p["address"], p["error"]) for p in places} == {(None, None)}


def test_address_of_a_place_named_by_its_menu(world):
    db.sql("UPDATE restaurants SET name = 'La Casa', lat = NULL, lng = NULL WHERE name = 'Cafe A'")
    save_menu("A", "Chicken salad")
    casa = next(p for p in search(world, min_rating=0).json["places"] if p["name"] == "La Casa")
    assert casa["address"] == "Street A" and casa["location"] == {"latitude": 39.4, "longitude": -0.3}


def test_search_is_saved_for_a_week(world, monkeypatch):
    first = search(world).json
    ai = menus.ask_ai
    monkeypatch.setattr(menus, "ask_ai", None)  # any AI call fails
    menus.understand.cache_clear()  # like after a restart
    lookups = world.lookups
    assert search(world, city=" valencia , es", dish="Healthy  chicken SALAD", min_rating=4.3).json == first
    assert (world.searches, world.lookups) == (1, lookups)

    monkeypatch.setattr(menus, "ask_ai", ai)
    search(world, city="Madrid")
    search(world, min_rating=4)
    assert world.searches == 3
    db.sql("UPDATE searches SET expires_at = '2020-01-01'")
    search(world)
    assert world.searches == 4
    assert len(db.sql("SELECT 1 FROM searches")) == 1  # old ones are deleted


def test_other_words_for_the_same_dish(world, monkeypatch):
    first = search(world, dish="chicken salad").json
    db.sql("UPDATE searches SET expires_at = '9999-01-01'")
    assert search(world, dish="salad with chicken").json == first
    assert search(world, dish="chicken-salad").json == first
    assert world.searches == 1
    [row] = db.sql("SELECT expires_at, words FROM searches")
    assert row["expires_at"].year == 9999  # not extended
    assert row["words"] == ["chicken salad", "salad with chicken", "chicken-salad"]

    monkeypatch.setattr(menus, "ask_ai", None)  # any AI call fails
    menus.understand.cache_clear()
    assert search(world, dish="salad with chicken").json == first


def test_search_with_errors_is_not_saved(world):
    world.lookup_status = 403
    first = search(world)
    assert first.json["state"] == "done" and get(world, first).json == first.json  # still there by its id
    world.lookup_status = 200
    assert not any(place["error"] for place in search(world).json["places"])
    assert world.searches == 2


def test_google_refuses_lookup(world, monkeypatch):
    monkeypatch.setattr(main, "MAX_WORKERS", 1)  # places one by one, so we know who gets the web searches
    world.lookup_status = 403
    places = {p["name"]: p for p in search(world).json["places"]}
    assert sum("403" in (p["error"] or "") for p in places.values()) == 3
    assert places["Cafe B"]["error"] is None and places["Cafe B"]["dishes"]  # web search found the menu
    assert world.web_searches == 2


def test_lookup_limit(world, monkeypatch):
    monkeypatch.setattr(maps, "MONTHLY_LOOKUPS", 2)
    monkeypatch.setattr(main, "MAX_WORKERS", 1)
    places = {p["name"]: p for p in search(world).json["places"]}
    assert world.lookups == 2
    assert places["Cafe B"]["dishes"] and not places["Cafe B"]["error"]  # web search works without Google


def test_cities(world, monkeypatch):
    monkeypatch.delenv("AI_API_KEY")  # the list needs no keys
    cities = world.client.get("/cities").json
    assert {"name": "Valencia", "country": "ES"} in cities and len(cities) > 100
    assert not {"RU", "BY", "UA"} & {found["country"] for found in cities}
    assert restaurants.find_city("malaga")["name"] == "Malaga" and restaurants.find_city("SAN SEBASTIAN, es")


def test_bad_requests(world):
    assert search(world, dish="").status_code == 400
    assert search(world, city=None).status_code == 400
    assert search(world, min_rating="high").status_code == 400
    for unknown in ("Atlantis", "Valencia, VE", "Valencia, Spain"):
        assert search(world, city=unknown).status_code == 400
    assert world.client.post("/discover", json=[1]).status_code == 400


def test_private_network_is_blocked():
    with pytest.raises(ValueError, match="Blocked"):
        menus.only_public(httpx.Request("GET", "http://127.0.0.1/"))


def test_matching():
    salmon = {"name": "Salmon pizza", "name_original": "Pizza salmone", "ingredients": ["cream"]}
    burger = {"name": "Hamburger", "name_original": "Hamburguesa"}
    assert found([["fish", "salmon"], ["pizza"]], salmon)[0]["match"] == "similar"
    assert found([["salmon"], ["pizza"]], salmon)[0]["match"] == "exact"
    assert found([["ham"]], burger) == []

    vegan = {"name": "Vegan burger", "name_original": "Hamburguesa vegana"}
    assert found([["burger"]], vegan, diet=[["vegan"]])
    assert not found([["burger", "hamburger"]], burger, diet=[["vegan"]])
    assert found([], vegan, diet=[["vegan"]])  # only "vegan", any dish
    yogurt = {"name": "Greek yogurt", "name_original": "Yogur", "ingredients": ["gluten-free granola"]}
    assert not found([["yogurt"]], yogurt, diet=[["gluten free"]])  # only the granola is gluten free
    assert not found([], yogurt, diet=[["gluten free"]])
    bread = {"name": "Gluten-free bread", "name_original": "Pan sin gluten"}
    assert found([["bread"]], bread, diet=[["gluten free"]])


def test_plurals():
    for word, text in (
        ("anchovy", "Anchovies"),
        ("anchovies", "anchovy"),
        ("prawn", "Large prawns"),
        ("curry", "curry"),
        ("tomato", "Tomatoes"),
    ):
        assert found([[word]], text), word


def test_accents():
    for word, text in (("jamon", "Jamón ibérico"), ("jamón", "Jamon"), ("creme brulee", "Crème brûlée")):
        assert found([[word]], text)[0]["match"] == "exact", word


def test_one_word_of_every_group():
    dishes = ("Chicken salad", "Tuna poke", "Chicken soup", {"name": "Green bowl", "ingredients": ["chicken"]})
    matches = [(dish["name"], dish["match"]) for dish in found([["chicken"], ["salad", "bowl"]], *dishes)]
    assert matches == [("Chicken salad", "exact"), ("Green bowl", "similar")]


@pytest.mark.parametrize("word", ["'", '"', "&", "|", "!", ":*", "a'); DROP TABLE dishes; --", "pizza | soup", "the"])
def test_words_are_only_words(word):
    """Quotes, query operators and stop words: no error, and they don't match everything."""
    assert found([[word]], "Margherita pizza", "Soup") == []
    assert [dish["name"] for dish in found([[word, "soup"]], "Margherita pizza", "Soup")] == ["Soup"]
    assert found([], "Soup", diet=[[word]]) == []


def test_prices_are_saved_in_cents():
    prices = [11.5, 9.99, 0.29, 0, None, float("nan"), 1e12]
    save_menu("A", *({"name": f"Soup {i}", "price": price, "currency": "EUR"} for i, price in enumerate(prices)))
    assert [dish["price"] for dish in load("A")["dishes"]] == [11.5, 9.99, 0.29, 0, None, None, None]
    assert [row["price_cents"] for row in db.sql("SELECT price_cents FROM dishes ORDER BY id")][:3] == [1150, 999, 29]


def test_failed_reading_keeps_old_dishes(world, monkeypatch):
    search(world)
    old = load("A")

    break_reading(monkeypatch)
    checked_at = restaurant("A")["checked_at"]
    assert check("A")["result"] == "failed"
    menu = load("A")
    assert menu["menus"] == old["menus"]
    assert restaurant("A")["checked_at"] > checked_at and restaurant("A")["state"] == "ready"


def test_checked_by_many_at_once(world):
    """One reads the menu, the others wait and take the result."""
    release = threading.Barrier(8)

    def update(_):
        one = place("A")
        release.wait(5)
        return menus.update(one, menus.from_website)["dishes"]

    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(update, range(8)))
    assert [len(dishes) for dishes in answers] == [2] * 8 and world.read == 1
    assert len(load("A")["dishes"]) == 2


@pytest.mark.parametrize(
    ("typed", "diet"),
    [
        ("vegan burger", "vegan"),
        ("hamburguesa vegana", "vegan"),
        ("plato vegano", "vegan"),
        ("pizza vegetariana", "vegetarian"),
        ("veggie burger", "vegetarian"),
        ("pizza sin gluten", "gluten free"),
        ("pizza without gluten", "gluten free"),
        ("gluten-free pizza", "gluten free"),
        ("lactose free cake", "lactose free"),
    ],
)
def test_diet_that_ai_missed(monkeypatch, typed, diet):
    menus.understand.cache_clear()
    monkeypatch.setattr(menus, "ask_ai", lambda *_: query_for([["burger"]]))
    assert [group[0] for group in menus.understand(typed).diet] == [diet]
    menus.understand.cache_clear()
    monkeypatch.setattr(menus, "ask_ai", lambda *_: query_for([["burger"]], diet=[["plant based", diet]]))
    assert menus.understand(typed).diet == [["plant based", diet]]  # AI has it: no second group


def test_diet_search_has_no_google_text(world, monkeypatch):
    query = query_for([["salad"]])
    understood_as(monkeypatch, query)
    answer = search(world, dish="vegan salad").json
    assert answer["google"] == {"summary": None, "sources": []}
    assert answer["places"] and not any(place["dishes"] for place in answer["places"])


def test_allergens_and_diets_are_saved_and_returned(world):
    places = {p["name"]: p for p in search(world).json["places"]}
    dish = places["Cafe A"]["dishes"][0]
    assert (dish["allergens"], dish["diets"]) == (["milk", "eggs"], [])  # no duplicates
    assert [d["diets"] for d in load("A")["dishes"]] == [[], ["vegetarian"]]
    save_menu("old", "Soup")  # from before we asked for them
    [place] = search_in("old", query_for([["soup"]]))
    assert (place["dishes"][0]["allergens"], place["dishes"][0]["diets"]) == (None, None)
    assert db.sql("SELECT count(*) AS n FROM dishes WHERE allergens IS NULL AND diets IS NULL")[0]["n"] == 1


def test_diet_marked_on_the_menu():
    dishes = (
        {"name": "Falafel burger", "diets": ["vegan"]},
        {"name": "Cheese burger", "diets": ["vegetarian", "gluten free"]},
        {"name": "Vegan burger", "diets": []},
        {"name": "Beef burger", "diets": []},
        "Old burger",
    )

    def names(*diet, **query):
        return {dish["name"] for dish in found([["burger"]], *dishes, diet=list(diet), **query)}

    assert names(["vegan", "plant based"]) == {"Falafel burger", "Vegan burger"}
    assert names(["vegetarian", "veggie", "vegan"]) == {"Falafel burger", "Cheese burger", "Vegan burger"}
    assert names(["Gluten-free", "celiac"]) == {"Cheese burger"}
    assert names(["vegan"], ["gluten free"]) == set()  # every diet
    save_menu("Y", {"name": "Falafel", "diets": ["vegan"]})
    query = query_for([["berry"], ["falafel"]], main="falafel", diet=[["vegan"]])
    assert search_in("Y", query)[0]["dishes"][0]["match"] == "partial"


def test_old_version_reads_an_unchanged_menu_again(world, monkeypatch):
    search(world)
    read = world.read
    assert check("A")["result"] == "unchanged"
    assert world.read == read
    db.sql("UPDATE menus SET attributes = attributes || '{\"version\": 0}'")  # all: B has the same menu
    assert check("A")["result"] == "read"
    assert (world.read, load("A")["menus"][0]["version"]) == (read + 1, menus.MENU_VERSION)

    set_version("A", 0)
    old = load("A")

    break_reading(monkeypatch)
    assert check("A")["result"] == "failed"
    assert (load("A")["dishes"], load("A")["menus"][0]["version"]) == (old["dishes"], 0)


def test_branches_share_one_reading(world, monkeypatch):
    release = hold(monkeypatch, menus, "ask_ai", when=lambda agent, _: agent is menus.reader)
    for branch in ("1A", "2A", "3A"):
        add_restaurant(branch)
    places = [place(branch) for branch in ("1A", "2A", "3A")]
    with ThreadPoolExecutor(3) as pool:
        jobs = [pool.submit(menus.update, one, menus.from_website) for one in places]
        until(lambda: menus.reading)
        time.sleep(0.2)  # the others arrive
        release.set()
    assert [job.result()["result"] for job in jobs] == ["read"] * 3 and world.read == 1
    assert all(len(load(branch)["dishes"]) == 2 for branch in ("1A", "2A", "3A")) and not menus.reading


def test_refresh(world, monkeypatch):
    def saved(google_id, name, version=menus.MENU_VERSION, old=True):
        save_menu(google_id, "Soup", name=name, url=f"https://{google_id}.example/carta", version=version)
        if old:
            long_ago(google_id)

    db.sql("DELETE FROM restaurants")
    saved("fresh", "Fresh", old=False)
    add_restaurant("empty", "Never checked")
    saved("version", "Old version", version=None, old=False)
    saved("old", "Old date")
    saved("limit", "Limit")
    saved("bad", "Broken")
    check("old")  # its hash
    long_ago("old")
    db.sql("INSERT INTO searches (city_id, dish, state, expires_at) VALUES (%s, 'd', 'done', now())", city()["id"])
    read_menu = menus.read_menu

    def read(page, old_hash, place):
        url = page["url"]
        if "limit" in url:
            raise LimitReached("AI limit is used")
        if "bad" in url:
            raise ValueError("broken")
        return read_menu(page, old_hash, place)

    monkeypatch.setattr(menus, "read_menu", read)
    output = main.app.test_cli_runner().invoke(args=["refresh"]).output.splitlines()
    assert output == [
        "Old version: 2 dishes",
        "Old date: 2 dishes",
        "Limit: error: AI limit is used",
        "Broken: error: can't read the menu, the old dishes stay",
        "1 read, 1 unchanged, 2 failed",
    ]
    assert db.sql("SELECT 1 FROM searches") == [] and world.web_searches == 0
    assert [len(load(i)["dishes"]) for i in ("limit", "bad", "fresh")] == [1, 1, 1]
    assert [restaurant(i)["state"] for i in ("limit", "bad", "empty")] == ["failed", "ready", "no_website"]
    assert main.outdated_menus() == []  # all were checked just now


def cafe(name):
    return {"name": name, "city": city(), "restaurant": None}


def test_site_of_several_restaurants(monkeypatch):
    pages = {
        "/": "<a href='https://x.example/san-tommaso'>Us</a><a href='/santa-rita'>Web</a><a href='/san-tommaso'>Web</a>",
        "/san-tommaso": "<a href='/carta.pdf'>Carta</a>",
        "/plain": "<a href='/plain'>San Tommaso</a><a href='/santa-rita'>Web</a>",
        "/broken": "<a href='/missing'>San Tommàso</a>",
    }

    serve(monkeypatch, pages)
    site = "https://group.example"
    assert menus.website_links(f"{site}/", cafe("San Tommaso")) == [[f"{site}/carta.pdf"], [f"{site}/"]]
    pages["/www"] = f"<a href='{site}/san-tommaso'>Web</a>"  # the same site without www
    assert menus.website_links("https://www.group.example/www", cafe("San Tommaso"))[0] == [f"{site}/carta.pdf"]
    assert menus.website_links(f"{site}/", cafe("Other")) == [[f"{site}/"]]
    assert menus.website_links(f"{site}/plain", cafe("San Tommaso")) == [[f"{site}/plain"]]
    assert menus.website_links(f"{site}/broken", cafe("San Tommaso")) == [[f"{site}/broken"]]


@pytest.mark.parametrize(("status", "found_by"), [(200, "website"), (403, "web search")])
def test_own_website_before_web_search(world, status, found_by):
    """The link from web search still works when Google refuses."""
    save_menu("A", "Soup", url="https://b.example/carta", version=0)
    db.sql('UPDATE menus SET attributes = attributes || \'{"found_by": "web search"}\'')
    world.lookup_status = status
    menu = check("A")
    assert (menu["found_by"], len(menu["dishes"])) == (found_by, 2)


def test_our_website_before_google(world):
    db.sql("UPDATE restaurants SET website = 'https://a.example/' WHERE name = 'Cafe A'")
    db.sql("UPDATE restaurants SET website = 'https://10.0.0.1:x/' WHERE name = 'Cafe C'")
    db.sql("UPDATE restaurants SET address = %s", Jsonb({"street": "Our street", "city": "Valencia"}))
    places = {p["name"]: p for p in search(world).json["places"]}
    assert places["Cafe A"]["menu"]["found_by"] == "website"
    assert places["Cafe A"]["address"] == "Our street, Valencia"
    assert world.lookups == 3  # not for A. For C yes: our website is broken


def test_saved_menus_before_google(world, monkeypatch):
    monkeypatch.setattr(main, "MAX_WORKERS", 1)  # one by one, so C and B get the two web searches
    db.sql("UPDATE restaurants SET name = 'Cafè A' WHERE name = 'Cafe A'")
    search(world, min_rating=0)
    searches = world.searches

    release = hold(monkeypatch, maps, "search_places")
    first = post(world, dish="chicken bowl", city="Valencia, ES", min_rating=0)  # Google has not answered
    assert (first.status_code, first.json["total"], first.json["checked"]) == (202, None, 0)
    saved = {p["name"]: p for p in first.json["places"]}
    assert set(saved) == {"Cafè A", "Cafe B"}
    cafe = saved["Cafè A"]
    assert cafe["location"] == {"latitude": 39.4, "longitude": -0.3}
    assert cafe["menu"] == {"url": "https://a.example/carta", "found_by": "website"}
    assert cafe["maps_url"].endswith("query_place_id=A") and first.json["google"]["summary"] is None
    assert cafe["dishes"][0]["name_original"] == "Ensalada de pollo"
    release.set()
    finish()
    done = get(world, first).json
    assert world.searches == searches + 1  # fewer than 5 places: Google is asked
    assert sorted(place_names(done)) == ["Cafe B", "Cafe C", "Cafe low", "Cafè A"]  # together, no duplicates

    assert post(world, dish="chicken bowl", city="Rome", min_rating=0).json["places"] == []
    assert post(world, dish="chicken bowl", min_rating=4).json["places"] == []  # their rating is unknown


def test_maps_link_without_google_id(world):
    """A place that Google has not shown us yet: the link looks for its name and address."""
    save_menu("A", "Chicken salad")
    db.sql("UPDATE restaurants SET address = %s", Jsonb({"street": "Our street, 5", "city": "Valencia"}))
    db.sql("DELETE FROM restaurant_sources")
    [row] = menus.search(QUERY, city()["id"])
    link = main.saved_place(row)["maps_url"]
    assert link == "https://www.google.com/maps/search/?api=1&query=Cafe+A%2C+Our+street%2C+5%2C+Valencia"


def test_enough_saved_places_need_no_google(world):
    for number in range(4):
        save_menu(str(number), "Chicken salad", name=f"Saved {number}")
    save_menu("similar", "Chicken bowl", name="Similar")
    save_menu("other", "Soup", name="Other")
    first = post(world, min_rating=0)
    assert (first.status_code, first.json["state"], first.json["total"]) == (200, "done", None)
    assert len(first.json["places"]) == 5 and (world.searches, world.lookups, world.read) == (0, 0, 0)
    assert post(world, min_rating=0).json == first.json  # saved for a week

    more = search(world, min_rating=0, more=True)
    assert (more.json["total"], world.searches) == (4, 1) and more.json["id"] != first.json["id"]
    assert {"Saved 0", "Similar", "Cafe A"} <= set(place_names(more.json))
    assert post(world, min_rating=0, more=True).json == more.json == post(world, min_rating=0).json  # not asked twice
    assert world.searches == 1


def test_four_saved_places_are_not_enough(world):
    for number in range(4):
        save_menu(str(number), "Chicken salad", name=f"Saved {number}")
    save_menu("part", "Greek salad", name="Only the main food")
    assert post(world, min_rating=0).status_code == 202
    finish()
    assert world.searches == 1


def test_only_the_main_food_in_saved_menus(world):
    save_menu("A", "Chicken salad")
    query = QUERY.model_copy(update={"groups": [["berry"], ["salad"]]})
    assert [place["restaurant"] for place in menus.search(query, city()["id"])] == ["Cafe A"]
    assert menus.search(query.model_copy(update={"main": "berry"}), city()["id"]) == []


def test_fruit_before_plain_for_berry():
    dishes = ("Tiramisu", "Mango cake", {"name": "Tiramisu de la casa", "ingredients": ["mangoes", "cream"]})
    save_menu("X", *dishes)
    query = query_for([["berry"], ["tiramisu"]], main="tiramisu", wider=["fruit", "mango"])
    [cafe] = search_in("X", query)
    matches = [(dish["name"], dish["match"]) for dish in cafe["dishes"]]
    assert matches == [("Tiramisu de la casa", "near"), ("Tiramisu", "partial")]


def test_menu_from_a_contact_page(monkeypatch):
    pages = {"/san-tommaso/": "<a href='/carta.pdf'>Carta</a>", "/san-tommaso/home/contact/": "Call us", "/": "Hi"}

    serve(monkeypatch, pages)
    page = "https://group.example/san-tommaso/home/contact/"
    assert menus.website_links(page, cafe("San Tommaso")) == [["https://group.example/carta.pdf"], [page]]
    assert menus.parents("https://instagram.com/x/y", "San Tommaso") == []


def test_diet_in_the_wrong_list(world, monkeypatch):
    groups = [["vegetarian", "vegan"], ["burger", "veggie burger"]]
    answer = query_for(groups)
    monkeypatch.setattr(menus, "ask_ai", lambda *_: answer)
    query = menus.understand("vegetarian burger")
    assert (query.groups, query.diet) == ([groups[1]], [groups[0]])


def as_file(kind, size=(1000, 1400), pages=1):
    out = io.BytesIO()
    page = Image.new("RGB", size)
    page.save(out, kind, **({"save_all": True, "append_images": [page] * (pages - 1)} if kind == "PDF" else {}))
    return out.getvalue()


@pytest.mark.parametrize(
    ("page", "sent"),
    [
        ("<iframe src='/files/food.pdf'></iframe>", 3),  # PDF inside the page
        ("<p>Our menu</p><a href='/files/food.pdf'>Download</a>", 3),
        ("<img src='/a.jpg'>", 1),  # only a picture, no text
        ("<img src='/icon.jpg'><img src='/logo.png'><img src='/a.jpg'>", 1),
        ("<img src='/tall.jpg'>", 3),
        ("<img src='/missing.jpg'><img src='/a.jpg'>", 1),
    ],
)
def test_menu_in_files(world, monkeypatch, page, sent):
    files = {
        "/files/food.pdf": as_file("PDF", pages=3),
        "/a.jpg": as_file("JPEG"),
        "/icon.jpg": as_file("JPEG", (64, 64)),
        "/tall.jpg": as_file("JPEG", (1000, 5500)),
    }

    def website(request):
        path = request.url.path
        if path == "/":
            return httpx.Response(200, headers={"content-type": "text/html"}, text=page)
        # Wrong content type on purpose: some servers do it.
        return httpx.Response(200, content=files[path]) if path in files else httpx.Response(404)

    prompts = []
    monkeypatch.setattr(menus, "web", httpx.Client(transport=httpx.MockTransport(website)))
    monkeypatch.setattr(menus, "ask_ai", lambda _, prompt: prompts.append(prompt) or menus.Dishes(dishes=DISHES))
    menu = read_alone("https://a.example/")
    digest, dishes = menu["hash"], menu["dishes"]
    assert sum(not isinstance(part, str) for part in prompts[0]) == sent
    assert len(dishes) == 3
    assert read_alone("https://a.example/", {digest}) == {"hash": digest}
    files["/files/food.pdf"] = files["/a.jpg"] = files["/tall.jpg"] = as_file("JPEG", (900, 900))
    assert read_alone("https://a.example/", {digest})["dishes"]  # same link, new file


def test_broken_file(world, monkeypatch):
    broken = httpx.MockTransport(lambda _: httpx.Response(200, content=b"%PDF-1.4 broken"))
    monkeypatch.setattr(menus, "web", httpx.Client(transport=broken))
    with pytest.raises(ValueError, match="Can't read"):
        read_alone("https://a.example/menu.pdf")


@pytest.mark.parametrize(("reported", "saved"), [(0.01, 0.01), (None, 0.21)])
def test_ai_cost(monkeypatch, reported, saved):
    """The real cost from OpenRouter wins. Our own price is only for when it is missing."""
    monkeypatch.setenv("AI_API_KEY", "x")
    monkeypatch.setattr(menus, "PRICE_IN", 0.21 / 1e6)

    async def run(prompt, *, usage, **_):
        usage.input_tokens, usage.cost = 1_000_000, reported
        return SimpleNamespace(output="ok")

    assert menus.ask_ai(SimpleNamespace(run=run), "hi") == "ok"
    assert db.sql("SELECT ai_usd FROM usage")[0]["ai_usd"] == pytest.approx(saved)
    menus.ask_ai(SimpleNamespace(run=run), "hi")  # the month adds up
    assert db.sql("SELECT ai_usd FROM usage")[0]["ai_usd"] == pytest.approx(2 * saved)


@pytest.mark.parametrize(
    ("status", "message", "expected"),
    [
        (403, "Key limit exceeded (weekly limit). Manage it using https://openrouter.ai", LimitReached),
        (402, "Insufficient credits", LimitReached),
        (403, "This text is not allowed", ModelHTTPError),
        (429, "Too busy, limit exceeded", ModelHTTPError),
    ],
)
def test_ai_limit_of_openrouter(monkeypatch, status, message, expected):
    """We have no limit of our own. Theirs has another error for each reason."""
    monkeypatch.setenv("AI_API_KEY", "x")

    async def run(*_, **__):
        raise ModelHTTPError(status, "flash", {"message": message})

    db.sql("INSERT INTO usage (month, ai_usd) VALUES (%s, 1000)", menus.maps.month())
    with pytest.raises(expected):
        menus.ask_ai(SimpleNamespace(run=run), "hi")


def test_group_menus_come_after_the_everyday_menu() -> None:
    html = b'<a href="/menu-grupos">VER MENU</a><a href="/menu-navidad">VER MENU</a><a href="/carta">Carta</a>'
    links = menus.menu_links(html, "https://example.com/")
    assert links[0] == "https://example.com/carta"
    assert len(links) == 3  # still tried if there is nothing else


def test_results_grow(world, monkeypatch):
    release = hold(monkeypatch, main, "check_web", lambda place: place["google_id"] == "B")
    first = post(world)
    assert first.status_code == 202
    assert (first.json["state"], first.json["places"], first.json["error"]) == ("searching", [], None)

    answer = until(lambda: (a := get(world, first).json)["checked"] == 3 and a)
    assert (answer["state"], answer["total"], answer["google"]["summary"]) == ("searching", 4, "Cafes [0]")
    assert place_names(answer) == ["Cafe A", "Cafe C"]  # B is still checked: only counted
    release.set()
    finish()
    answer = get(world, first).json
    assert (answer["state"], answer["checked"], place_names(answer)) == ("done", 4, ["Cafe A", "Cafe B", "Cafe C"])


def test_same_search_is_joined(world, monkeypatch):
    release = hold(monkeypatch, maps, "search_places")
    first = post(world, dish="chicken salad")
    for dish in ("Chicken  SALAD", "salad with chicken"):  # the typed words, then the standard name
        again = post(world, dish=dish)
        assert (again.status_code, again.json["id"]) == (202, first.json["id"])
    release.set()
    finish()
    assert world.searches == 1


def test_parallel_requests_make_one_search(world, monkeypatch):
    ai, together = menus.ask_ai, threading.Barrier(4)

    def all_at_once(agent, prompt):
        if agent is menus.understander:
            together.wait(5)
        return ai(agent, prompt)

    monkeypatch.setattr(menus, "ask_ai", all_at_once)
    monkeypatch.setattr(menus, "understand", menus.understand.__wrapped__)  # no shared cache
    release = hold(monkeypatch, maps, "search_places")
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _: post(world), range(4)))
    release.set()
    assert {answer.status_code for answer in answers} == {202}
    assert len({answer.json["id"] for answer in answers}) == 1
    finish()
    assert world.searches == 1


def test_crash_in_the_background(world, monkeypatch):
    check = main.check_website

    def broken(place):
        if place["google_id"] == "B":
            raise KeyError("bug")
        return check(place)

    monkeypatch.setattr(main, "check_website", broken)
    answer = search(world).json
    assert (answer["state"], answer["error"]) == ("failed", "The search failed. Please search again.")
    monkeypatch.setattr(main, "check_website", check)
    again = search(world).json
    assert again["state"] == "done" and again["id"] != answer["id"]


def test_stopped_search(world):
    old = datetime.now(UTC) - timedelta(minutes=7)
    [row] = db.sql(
        "INSERT INTO searches (city_id, dish, min_rating, answer, created_at) "
        "VALUES (%s, 'healthy chicken salad', 4.3, %s, %s) RETURNING id",
        city()["id"],
        Jsonb({"places": [{"name": "Kept"}]}),
        old,
    )
    answer = world.client.get(f"/discover/{row['id']}").json
    assert (answer["state"], answer["error"], place_names(answer)) == ("failed", states.STOPPED, ["Kept"])
    again = post(world)
    assert again.status_code == 202 and again.json["id"] != str(row["id"])
    for unknown in ("0197c000-0000-7000-8000-000000000000", "abc"):
        response = world.client.get(f"/discover/{unknown}")
        assert response.status_code == 404 and response.json["error"]


def test_time_is_up(world, monkeypatch):
    monkeypatch.setattr(main, "SEARCH_SECONDS", 0.5)
    release = hold(monkeypatch, menus, "read_menu", lambda page, *_: "b.example" in page["url"])
    first = post(world)
    answer = until(lambda: (a := get(world, first).json)["state"] == "done" and a)
    assert (answer["checked"], answer["total"], place_names(answer)) == (3, 4, ["Cafe A", "Cafe C"])
    assert db.sql("SELECT 1 FROM searches WHERE expires_at <= now()")
    release.set()
    finish()
    assert load("B")["dishes"]  # saved for next time
    assert get(world, first).json == answer  # but the finished row stays


def test_late_menu_does_not_change_a_newer_search(world, monkeypatch):
    monkeypatch.setattr(main, "SEARCH_SECONDS", 0.5)
    release = hold(monkeypatch, menus, "read_menu", lambda page, *_: "b.example" in page["url"])
    first = post(world)
    until(lambda: get(world, first).json["state"] == "done")
    monkeypatch.setattr(main, "SEARCH_SECONDS", 300)
    newer = post(world)  # the first one expired at once, so this is a new row
    assert newer.json["id"] != first.json["id"]
    [row] = db.sql("SELECT id FROM searches")
    assert str(row["id"]) == newer.json["id"]
    release.set()
    finish()
    assert get(world, newer).json["state"] == "done"


@pytest.mark.parametrize("own", [True, False])
def test_google_fails(world, monkeypatch, own):
    if own:
        save_menu("own", "Chicken salad", name="Own")

    def refuses(question):
        raise LimitReached("Google limit is used")

    monkeypatch.setattr(maps, "search_places", refuses)
    answer = search(world, min_rating=0).json
    expected = ("done", None, ["Own"]) if own else ("failed", "Google limit is used", [])
    assert (answer["state"], answer["error"], place_names(answer)) == expected
    assert answer["total"] is None and db.sql("SELECT 1 FROM searches WHERE expires_at <= now()")


def test_similar_dishes():
    query = query_for([["salmon"], ["pancake"]], main="pancake")
    query.similar = ["salmon crepe", "salmon blini"]
    brunch = {"name": "Eggs Benedict brunch", "ingredients": ["salmon", "pancake syrup"]}
    crepe = {"name": "Crepe", "ingredients": ["smoked salmon"]}
    save_menu("X", brunch, crepe, "Blueberry pancake", "Salmon cake")

    def matches(q):
        return [(d["name"], d["match"]) for p in search_in("X", q) for d in p["dishes"]]

    # the brunch is not a pancake
    assert matches(query) == [("Crepe", "alternative"), ("Blueberry pancake", "partial")]
    assert matches(query.model_copy(update={"diet": [["vegan"]]})) == []
    save_menu("Y", "Salmon crepe", {"name": "Pancake", "ingredients": ["salmon"]}, "Salmon pancake")
    [cafe] = search_in("Y", query)
    assert [d["match"] for d in cafe["dishes"]] == ["exact", "similar", "alternative"]


def test_best_match_first_and_near_only_without_it(world):
    query = query_for([["salmon"], ["pancake"]], main="pancake")
    query.similar = ["salmon crepe"]
    save_menu("1", "Salmon crepe", "Plain pancake", name="Crepes")

    def found_places():
        return main.matching_places(menus.search(query, city()["id"]), query, [])

    [cafe] = found_places()
    assert [d["match"] for d in cafe["dishes"]] == ["alternative", "partial"]  # one place, all its dishes
    save_menu("2", "Salmon pancake", name="Pancakes")
    assert [(p["name"], [d["match"] for d in p["dishes"]]) for p in found_places()] == [
        ("Pancakes", ["exact"]),
        ("Crepes", ["alternative"]),
    ]


def test_maybe(world):
    overture_file(
        ("Açaí House", 39.4, -0.36),
        ("The Acais", 39.41, -0.36),
        ("Acaiteria", 39.42, -0.36),  # not a whole word
        ("Vegan Acai", 39.43, -0.36),
        ("Acai Closed", 39.44, -0.36, "[]", "temporarily_closed"),
        ("Acai Known", 39.45, -0.36),
        ("Bowl Place", 39.46, -0.36),
    )
    restaurants.import_overture()
    add_restaurant("K", "Acai Known, Valencia", 39.4501, -0.36)
    save_menu("K", "Soup")
    here = city()["id"]
    bowl = query_for([["acai"], ["bowl", "poke"]], main="bowl")
    found = main.maybe_places(here, bowl)
    assert [p["name"] for p in found] == ["Açaí House", "The Acais", "Vegan Acai"]
    assert found[0]["address"] == "Overture street, Valencia" and "A%C3%A7a%C3%AD+House" in found[0]["maps_url"]
    assert [p["name"] for p in main.maybe_places(here, query_for([["bowl"]], main="bowl"))] == ["Bowl Place"]
    vegan = bowl.model_copy(update={"diet": [["vegan"]]})
    assert [p["name"] for p in main.maybe_places(here, vegan)] == ["Vegan Acai"]
    assert main.maybe_places(city("Rome")["id"], bowl) == main.maybe_places(here, query_for([])) == []


def test_maybe_in_the_answer(world):
    add_restaurant("1", "Chicken House", 39.0, -0.3)
    add_restaurant("2", "Cafe A Chicken", 39.4, -0.3)
    first = search(world, min_rating=0).json
    assert [p["name"] for p in first["maybe"]] == ["Chicken House"]  # the other one is Cafe A, already there
    assert search(world, min_rating=4).json["maybe"] == []


def test_place_that_only_google_knows(world, monkeypatch):
    """Google's name and location are never saved. The name on the menu is."""
    ai = menus.ask_ai
    written = {"name": None}

    def reader(agent, prompt):
        if agent is menus.reader:
            return menus.Dishes(dishes=DISHES, restaurant_name=written["name"])
        return ai(agent, prompt)

    monkeypatch.setattr(menus, "ask_ai", reader)
    monkeypatch.setattr(main, "MAX_WORKERS", 1)  # one by one, so we know who gets the web searches
    db.sql("DELETE FROM restaurants")
    names = place_names(search(world, min_rating=0).json)
    assert "Cafe A" in names and db.sql("SELECT 1 FROM restaurants") == []  # shown, not saved

    db.sql("DELETE FROM searches")
    written["name"] = "La  Casa"
    answer = search(world, min_rating=0).json
    rows = db.sql("SELECT name, lat, website, address FROM restaurants")
    assert {tuple(row.values()) for row in rows} == {("La Casa", None, None, None)}
    shown = next(p for p in answer["places"] if p["name"] == "La Casa")
    assert shown["dishes"][0]["name"] == "Chicken salad" and shown["location"]  # the location is only in the answer
    lookups = world.lookups
    db.sql("DELETE FROM searches")
    search(world, min_rating=0)
    assert restaurant("A")["name"] == "La Casa" and world.lookups == lookups + 2  # C and low: still unknown


@pytest.mark.parametrize(
    ("error", "status"), [(ValueError("not a dish"), 400), (LimitReached("AI limit is used"), 429)]
)
def test_ai_refuses_the_words(world, monkeypatch, error, status):
    def refuses(dish):
        raise error

    monkeypatch.setattr(menus, "understand", refuses)
    response = post(world, dish="abc")
    assert (response.status_code, response.json) == (status, {"error": str(error)})
    assert db.sql("SELECT 1 FROM searches") == []
