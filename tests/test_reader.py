"""Reading the menus of a restaurant: which links, several menus, languages, robots.txt."""

import io
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pypdfium2
import pytest

import app as main
import db
import maps
import menus
import overture
import restaurants
from db import LimitReached
from helpers import add_restaurant, check, city, load, overture_file, place, restaurant, save_menu, until
from test_app import world  # noqa: F401

SITE = "https://a.example"
FOOD = "<p>Sopa 5,50</p><p>Paella 14,00</p><p>Tortilla 7,00</p><p>Pollo 11,50</p><p>Flan 4,50</p>"


def dish(name, price, original=None):
    more = {"ingredients": [], "allergens": [], "diets": [], "currency": "EUR"}
    return menus.Dish(name=name, name_original=original or name, price=price, **more)


@pytest.fixture
def site(monkeypatch):
    """Pages of a.example by path. An AI that reads '<p>name price</p>'. site.read has the pages it was asked about."""
    menus.robots.cache_clear()

    # broken: the AI fails on a page with this text
    site = SimpleNamespace(pages={}, read=[], asked=[], name=None, broken="")

    def answer(request):
        path = request.url.raw_path.decode()
        site.asked.append(path)
        page = site.pages.get(path)
        if isinstance(page, Exception):
            raise page
        if page is None or isinstance(page, int):
            return httpx.Response(page or 404)
        if page.startswith("->"):
            return httpx.Response(302, headers={"location": page[2:]})
        return httpx.Response(200, headers={"content-type": "text/html"}, text=page)

    def ai(agent, prompt):
        assert agent is menus.reader
        lines = [line.rsplit(" ", 1) for line in prompt[0].splitlines()]
        site.read.append(lines[0][0])
        if site.broken and site.broken in prompt[0]:
            raise LimitReached("AI limit is used")
        dishes = [
            dish(line[0], float(line[1].replace(",", "."))) for line in lines if len(line) == 2 and "," in line[1]
        ]
        return menus.Dishes(dishes=dishes, language="es", restaurant_name=site.name)

    hooks = {"request": [menus.only_allowed]}
    client = httpx.Client(transport=httpx.MockTransport(answer), follow_redirects=True, event_hooks=hooks)
    monkeypatch.setattr(menus, "web", client)
    monkeypatch.setattr(menus, "ask_ai", ai)
    row = add_restaurant("A", website=f"{SITE}/")
    db.sql("DELETE FROM restaurant_sources")  # no Google in these tests
    site.check = lambda: check(None, name="Cafe A", restaurant=restaurants.get(row["id"]))
    site.row = lambda: restaurants.get(row["id"])
    site.state = lambda: site.row()["state"]
    site.saved = lambda: menus.load(site.row())
    return site


def names(menu):
    return [one["name"] for one in menu["dishes"]]


def test_several_menus(site):
    site.pages = {
        "/": "<a href='/carta'>Carta</a><a href='/menu-postres'>Postres</a><a href='/menu-grupos'>Menú grupos</a>",
        "/carta": FOOD,
        "/menu-postres": "<p>Tarta 18,00</p>",
        "/menu-grupos": "<p>Grupo 30,00</p>",
    }
    assert site.check()["result"] == "read"
    menu = site.saved()
    assert [row["url"] for row in menu["menus"]] == [f"{SITE}/carta", f"{SITE}/menu-postres"]  # not the one for groups
    assert names(menu) == ["Sopa", "Paella", "Tortilla", "Pollo", "Flan", "Tarta"] and site.state() == "ready"
    assert db.sql("SELECT attributes->>'language' AS l FROM menus LIMIT 1") == [{"l": "es"}]

    # Nothing changed: no AI. Then only the changed one is read, the other keeps its row
    first = menu["menus"][0]["id"]
    assert site.check()["result"] == "unchanged" and len(site.read) == 2
    site.pages["/menu-postres"] = "<p>Helado 16,00</p>"
    assert site.check()["result"] == "read" and len(site.read) == 3
    assert names(site.saved())[-1] == "Helado" and site.saved()["menus"][0]["id"] == first

    # A page that does not open now keeps its dishes. A link that is gone takes them away
    site.pages["/carta"] = 500
    site.check()
    assert "Sopa" in names(site.saved())
    site.pages["/"] = "<a href='/menu-postres'>Postres</a>"
    site.check()
    assert names(site.saved()) == ["Helado"] and len(site.read) == 4  # only one dish: the home page is read too


@pytest.mark.parametrize(
    ("currency", "country", "saved"),
    [("USD", "ES", False), ("SEK", "ES", False), ("SEK", "SE", True), ("EUR", "SE", True), (None, "ES", True)],
)
def test_menu_in_foreign_money(site, monkeypatch, currency, country, saved):
    """An example menu in dollars is not saved, and not paid for twice."""
    db.sql("UPDATE cities SET country = %s WHERE id = %s", country, city()["id"])
    ask = menus.ask_ai

    def ai(agent, prompt):
        answer = ask(agent, prompt)
        for one in answer.dishes:
            one.currency = currency
        return answer

    monkeypatch.setattr(menus, "ask_ai", ai)
    site.pages = {"/": "<a href='/carta'>Carta</a>", "/carta": FOOD}
    site.check()
    assert (site.state(), len(site.saved()["menus"])) == (("ready", 1) if saved else ("no_menu", 0))
    read = list(site.read)
    site.check()
    assert site.read == read and read.count("Sopa") == 1


@pytest.mark.parametrize(
    ("price", "currency", "courses", "expected"),
    [(35, "EUR", 5, None), (16, "EUR", 5, 1600), (35, "EUR", 3, 3500), (155, "SEK", 5, 15500)],
)
def test_set_menu_price_on_courses(price, currency, courses, expected):
    """35 euros is for the whole menu, not for each course."""
    row = add_restaurant("A")
    dishes = [dish(f"Course {i}", price) for i in range(courses)] + [dish("Gourmet set menu", price), dish("Flan", 6)]
    read = [one.model_dump() | {"currency": currency} for one in dishes]
    with db.pool().connection() as conn:
        menus.add_menu(conn, row["id"], {"url": SITE, "hash": "h", "dishes": read})
    saved = {one["name"]: one["price_cents"] for one in db.sql("SELECT name, price_cents FROM dishes")}
    assert saved["Course 0"] == expected and saved["Flan"] == 600
    assert saved["Gourmet set menu"] == price * 100


def test_new_menu_on_a_known_site(site):
    site.pages = {"/": "<a href='/carta'>Carta</a>", "/carta": FOOD, "/menu-postres": "<p>Tarta 18,00</p>"}
    site.check()
    site.pages["/"] += "<a href='/menu-postres'>Postres</a>"
    site.check()
    assert len(site.saved()["menus"]) == 2 and len(site.read) == 2


def test_ai_fails_on_one_menu(site):
    """What we paid for is saved."""
    site.pages = {
        "/": "<a href='/carta'>Carta</a><a href='/menu-postres'>Postres</a>",
        "/carta": FOOD,
        "/menu-postres": "<p>Tarta 18,00</p>",
    }
    site.broken = "Tarta"
    assert site.check()["result"] == "read" and len(names(site.saved())) == 5
    site.pages["/carta"] = FOOD + "<p>Tarta 18,00</p>"
    with pytest.raises(LimitReached):  # now both
        site.check()
    assert site.state() == "failed" and len(names(site.saved())) == 5


@pytest.mark.parametrize(
    ("links", "expected"),
    [
        (["/es/carta", "/en/menu", "/fr/carte"], ["/es/carta"]),
        (["/carta", "/en/carta"], ["/carta"]),
        (["/carta-es.pdf", "/carta-en.pdf", "/postres-carta-es.pdf"], ["/carta-es.pdf", "/postres-carta-es.pdf"]),
        (["/carta", "/carta-vinos.pdf", "/menu/drinks", "/menu/wine-list"], ["/carta"]),
        (["/carta-comidas-y-bebidas", "/menu-provincia"], ["/carta-comidas-y-bebidas", "/menu-provincia"]),
        (["/carta?lang=es", "/carta?lang=en"], ["/carta?lang=es"]),
        (["/carta", "/menu"], ["/carta", "/menu"]),  # à la carte and the menu of the day
        (["/menu/pizza", "/menu/pasta"], ["/menu/pizza", "/menu/pasta"]),
        (["/menu/1", "/menu/2", "/menu/3", "/menu/4", "/menu/5"], ["/menu/1", "/menu/2", "/menu/3", "/menu/4"]),
        (["/menu-navidad"], ["/menu-navidad"]),  # nothing else
        (
            ["/carta-y-eventos", "/menus-empresas/", "/menu-nochebuena/", "/menu-ano-nuevo/", "/menu-a%C3%B1o-nuevo"],
            ["/carta-y-eventos"],
        ),
        (["/carta-verano-nuevo", "/menu-navidad"], ["/carta-verano-nuevo"]),
        (
            ["/uploads/2025/02/HUEY-CARTA-ESPANOL-2025.pdf", "/uploads/2025/05/HUEY-CARTA-INGLES-2025.pdf"],
            ["/uploads/2025/02/HUEY-CARTA-ESPANOL-2025.pdf"],
        ),
        (["/uploads/2025/02/carta.pdf", "/uploads/2025/05/carta.pdf"],) * 2,
    ],
)
def test_menu_links(links, expected):
    html = "".join(f"<a href='{link}'>Carta</a>" for link in links).encode()
    assert sorted(menus.menus_on(html, SITE, place("A"))) == sorted(SITE + link for link in expected)


@pytest.mark.parametrize(
    ("link", "text", "is_menu"),
    [
        ("https://web.gram-menu.com/?utm_source=menu", "GramMenu", False),  # who made the website
        ("https://carta.other.example/", "", False),
        ("https://carta.other.example/", "Ver menú", True),
        ("https://other.example/carta", "", True),
        ("https://carta.a.example/", "", True),  # our own site
    ],
)
def test_link_to_another_company(link, text, is_menu):
    assert menus.menu_links(f"<a href='{link}'>{text}</a>".encode(), "https://www.a.example/") == [link] * is_menu


@pytest.mark.parametrize("size", [(200, 1700), (1700, 200), (595, 842), (10, 9000)])
def test_long_pdf_page(size):
    with pypdfium2.PdfDocument.new() as pdf:
        pdf.new_page(*size)
        out = io.BytesIO()
        pdf.save(out)
    [page] = menus.pdf_pages(out.getvalue())
    assert max(page.size) <= 20_001
    assert bool(menus.pictures("application/pdf", out.getvalue())) == (size != (10, 9000))


def test_only_the_menu_part_counts(site):
    """Another date or news outside of the dishes: no AI. A new dish or price: AI."""
    page = "<p>Hoy es {}</p><p>Abierto</p><p>Hola</p><p>Carta</p>" + FOOD + "<p>Llámanos</p><p>Visitas {}</p>"
    site.pages = {"/": page.format("lunes", 1)}
    site.check()
    site.pages["/"] = page.format("martes", 2)
    assert site.check()["result"] == "unchanged" and len(site.read) == 1
    site.pages["/"] = page.format("martes", 2).replace("Flan 4,50", "Flan 4,90")
    assert site.check()["result"] == "read" and len(site.read) == 2
    site.pages["/"] = page.format("martes", 2).replace("<p>Flan", "<p>Ensalada</p><p>Flan")
    assert site.check()["result"] == "read" and len(site.read) == 3


def test_page_without_dishes_is_paid_once(site):
    site.pages = {"/": "<p>Bienvenidos</p>"}
    for _ in range(2):
        site.check()
        assert site.state() == "no_menu" and len(site.read) == 1
    site.pages["/"] = FOOD
    site.check()
    assert site.state() == "ready" and len(site.read) == 2


def test_other_branch_copies_the_menu(site):
    site.pages = {"/": FOOD}
    site.check()
    other = add_restaurant("B", website=f"{SITE}/?b", lat=39.4, lng=-0.3)
    site.pages["/?b"] = FOOD
    result = check(None, name="Cafe B", restaurant=restaurants.get(other["id"]))["result"]
    assert result == "read" and len(site.read) == 1
    assert names(menus.load(restaurants.get(other["id"]))) == names(site.saved())


def test_same_pdf_on_two_pages():
    def page(url, text, *files):
        return {"url": url, "text": text, "files": [("application/pdf", file) for file in files]}

    pages = [page("a", "A", b"1", b"1"), page("b", "B", b"1", b"2"), page("c", "", b"2"), page("d", "", b"3")]
    kept = [(one["url"], [body for _, body in one["files"]]) for one in menus.without_repeats(pages)]
    assert kept == [("a", [b"1"]), ("b", [b"2"]), ("d", [b"3"])]


def test_translation_is_not_a_second_menu(site):
    english = "<p>Soup 5,50</p><p>Paella 14,00</p><p>Omelette 7,00</p><p>Chicken 11,50</p><p>Custard 4,50</p>"
    site.pages = {
        "/": "<a href='/carta'>Carta</a><a href='/tourist-menu'>Menu</a>",
        "/carta": FOOD,
        "/tourist-menu": english,
    }
    site.check()
    assert names(site.saved()) == ["Sopa", "Paella", "Tortilla", "Pollo", "Flan"]


def test_option_of_a_dish():
    text = "Gyozas\nCarne de pollo\n5,50"
    dishes = [{"name_original": name, "price": 5.5} for name in ("Gyozas: carne de pollo", "Gyozas: gambas", "Ramen")]
    assert [one["name_original"] for one in menus.only_real(dishes, text)] == ["Gyozas: carne de pollo"]


NO = "User-agent: *\nDisallow: /carta\n"


@pytest.mark.parametrize(
    ("robots", "state"),
    [
        (404, "ready"),
        ("", "ready"),
        ("<html>Not found</html>", "ready"),
        ("User-agent: other\nDisallow: /", "ready"),
        (f"{NO}\nUser-agent: where-to-eat\nAllow: /", "ready"),
        ("->/", "ready"),  # to the home page
        (NO, "blocked"),
        ("\ufeffUser-agent: *\nDisallow: /", "blocked"),
        (500, "unreachable"),  # we don't know, so we don't read
    ],
)
def test_robots(site, robots, state):
    site.pages = {"/": "<a href='/carta'>Carta</a>", "/carta": FOOD, "/robots.txt": robots}
    site.check()
    assert site.state() == state
    assert ("/carta" in site.asked) == (state == "ready")
    if state != "unreachable":
        assert site.asked.count("/robots.txt") == 1  # once a day


def test_robots_after_a_redirect(site):
    site.pages = {"/": "->/carta", "/carta": FOOD, "/robots.txt": NO}
    site.check()
    assert "/carta" not in site.asked and site.state() == "blocked"
    assert menus.is_fresh(site.row())  # we don't ask again for 90 days


def test_blocked_site_keeps_old_dishes(world, monkeypatch):  # noqa: F811
    save_menu("A", "Soup")

    def blocked(*_):
        raise menus.Blocked("no")

    monkeypatch.setattr(menus, "download", blocked)
    check("A")
    assert restaurant("A")["state"] == "ready" and names(load("A")) == ["Soup"]


def test_places_we_want():
    bar = "alcoholic_beverage_venue"
    site = '["https://b.example/"]'
    rows = [
        ("Small Bar", 39.40, -0.3, "[]", None, bar),
        ("Bar on Facebook", 39.41, -0.3, '["https://facebook.com/b"]', None, bar),
        ("Bar with a site", 39.42, -0.3, site, None, bar),
        ("Bar Pepe", 39.43, -0.3, "[]", None, "tapas_bar"),
        ("Bodega Restaurante", 39.44, -0.3),
        ("Sportium", 39.45, -0.3, site, None, bar),
        ("Rocafort Pizza", 39.46, -0.3, site, None, "restaurant", "Rocafort"),
        ("Arrocería", 39.47, -0.3, "[]", None, "restaurant", "El Palmar"),
        ("Horchatería", 39.48, -0.3, "[]", None, "restaurant", "València"),
    ]
    overture_file(*rows)
    restaurants.import_overture()
    wanted = ["Arrocería", "Bar Pepe", "Bar with a site", "Bodega Restaurante", "Horchatería"]
    saved = db.sql("SELECT name FROM restaurants")
    assert sorted(row["name"] for row in saved) == wanted


@pytest.mark.parametrize(
    ("url", "side"),
    [
        ("https://asadorlavid.com/index.php?s=carta&codsec=5&subsec=11&tit=NOCHEVIEJA", True),
        ("https://asadorlavid.com/index.php?s=carta&codsec=5&subsec=11&tit=DIA%20UNO%20DE%20ENERO", True),
        ("https://a.example/menu-navideno", True),
        ("https://a.example/menuFestivities", True),
        ("https://a.example/Menu-Especial-Comida-1-Enero.pdf", True),
        ("https://www.grupogomez.es/los-gomez/carta/", False),
        ("https://a.example/menu-festivos", False),
        ("https://a.example/menu2026-enero-3.pdf", False),
        ("https://a.example/menu-21-enero", False),
    ],
)
def test_side_menu(url, side):
    assert menus.is_side_menu(url) == side


def test_place_without_a_website_is_checked(site, monkeypatch):
    """Google may know one."""
    add_restaurant("W")
    assert restaurant("W")["state"] == "no_website"
    monkeypatch.setattr(maps, "details", lambda _: {"websiteUri": f"{SITE}/google"})
    site.pages = {"/google": FOOD}
    check("W")
    assert restaurant("W")["state"] == "ready"


def test_import_removes_what_is_gone():
    places = [(name, 39.4 + number / 100, -0.3) for number, name in enumerate(("Stays", "Gone", "Read", "Googled"))]
    overture_file(*places)
    restaurants.import_overture()
    add = "INSERT INTO restaurant_sources SELECT 'google', %s, id FROM restaurants WHERE name = %s"
    db.sql(add, "G", "Googled")
    db.sql("UPDATE restaurants SET state = 'no_menu', checked_at = now() WHERE name = 'Read'")
    add_restaurant("R", "In Rome", 41.9, 12.5, where="Rome")
    overture_file(places[0])
    assert restaurants.import_overture()["removed"] == 1
    assert sorted(row["name"] for row in db.sql("SELECT name FROM restaurants")) == [
        "Googled",
        "In Rome",
        "Read",
        "Stays",
    ]


def read_menus(*args):
    return main.app.test_cli_runner().invoke(args=["read-menus", *args]).output.splitlines()


def test_read_menus_of_a_city(site, monkeypatch):
    bar, page = "alcoholic_beverage_venue", '["https://a.example/{}"]'
    rows = [
        ("Good Food", 39.40, -0.3, page.format("good")),
        ("Dead Site", 39.41, -0.3, page.format("dead")),
        ("Small Bar", 39.42, -0.3, page.format("bar"), None, bar),
        ("Bar Restaurante Pepe", 39.43, -0.3, page.format("pepe"), None, bar),
        ("Paella Delivery", 39.44, -0.3, page.format("delivery"), None, "food_delivery_service"),
        ("No Site", 39.45, -0.3),
    ]
    overture_file(*rows)
    restaurants.import_overture()
    cream = FOOD.replace("Sopa", "Crema")
    site.pages = {"/good": FOOD, "/pepe": cream, "/bar": FOOD, "/delivery": FOOD}
    monkeypatch.setattr(main, "MAX_WORKERS", 1)

    assert read_menus("Valencia", "--limit", "1") == ["Good Food: 5 dishes", "1 ready"]
    site.broken = "Crema"
    assert read_menus("Valencia") == [
        "Dead Site: no_menu",
        "Bar Restaurante Pepe: error: AI limit is used",
        "1 no_menu, 1 failed",
    ]
    site.broken = ""
    assert read_menus("Valencia") == [
        "Bar Restaurante Pepe: 5 dishes",
        "1 ready",
    ]  # the failed one again, not the dead one
    assert read_menus("Valencia") == ["nothing to read"]
    assert read_menus("Atlantis") == ["Error: We don't have the city Atlantis"]
    states = {row["name"]: row["state"] for row in db.sql("SELECT name, state FROM restaurants")}
    assert (states["Small Bar"], states["Paella Delivery"], states["No Site"]) == ("new", "new", "no_website")


@pytest.mark.parametrize(
    ("ours", "on_the_menu", "expected"),
    [
        ("Restaurant", "Ma Khin", "Ma Khin"),
        ("La Pizza", "Pizzería", "La Pizza"),  # not better
        ("La Taberna", None, "La Taberna"),
        ("Taberna Pepe", "Other", "Taberna Pepe"),  # ours is good
        ("Restaurante", "Cafe Next", "Restaurante"),  # we have Cafe Next at this place: the menu is saved anyway
    ],
)
def test_generic_name(site, ours, on_the_menu, expected):
    add_restaurant("N", "Café Next", 39.4, -0.3)
    db.sql("UPDATE restaurants SET name = %s, lat = 39.4, lng = -0.3 WHERE name = 'Cafe A'", ours)
    site.pages, site.name = {"/": FOOD}, on_the_menu
    site.check()
    [row] = db.sql("SELECT name, state FROM restaurants WHERE website IS NOT NULL")
    assert (row["name"], row["state"]) == (expected, "ready") and len(site.saved()["dishes"]) == 5


@pytest.mark.parametrize(
    ("page", "state"),
    [
        (500, "unreachable"),
        (429, "unreachable"),
        (httpx.ConnectTimeout("slow"), "unreachable"),
        (httpx.ConnectError("no such address"), "unreachable"),
        (404, "no_menu"),
        (403, "no_menu"),
        ("<p>Bienvenidos</p>", "no_menu"),
    ],
)
@pytest.mark.parametrize("path", ["/", "/carta"])
def test_website_is_down(site, path, page, state):
    """Down is not the same as "no menu": we try again, and it costs nothing."""
    site.pages = {"/": "<a href='/carta'>Carta</a>", path: page}
    site.check()
    row = site.row()
    assert row["state"] == state and menus.is_fresh(row)  # the next search does not try again at once
    db.sql("UPDATE restaurants SET checked_at = now() - interval '2 days'")
    assert menus.is_fresh(site.row()) == (state == "no_menu")

    site.pages = {"/": FOOD}  # it works again
    site.check()
    assert site.state() == "ready"


@pytest.mark.parametrize(("picture", "state"), [(503, "unreachable"), (404, "no_menu")])
def test_menu_picture_is_down(site, picture, state):
    site.pages = {"/": "<p>Nuestra carta</p><img src='/carta.jpg'>", "/carta.jpg": picture}
    for _ in range(2):
        site.check()
        assert site.state() == state and len(site.read) == 1  # the same page is not paid again
    site.pages["/"] = FOOD + "<img src='/carta.jpg'>"
    site.check()
    assert site.state() == "ready"


def test_branch_page_is_down(site, monkeypatch):
    monkeypatch.setattr(menus, "branch_link", lambda *_: f"{SITE}/branch")
    site.pages = {"/": "<p>Bienvenidos</p>", "/branch": 503}
    site.check()
    assert site.state() == "unreachable"


NO_DOMAIN = socket.gaierror(socket.EAI_NONAME, "no such address")


def days_later(days):
    """As if everything we know about the checks happened earlier."""
    db.sql(
        "UPDATE restaurants SET checked_at = checked_at - %(days)s, attributes = attributes || jsonb_strip_nulls("
        "jsonb_build_object('no_domain_since', (attributes->>'no_domain_since')::timestamptz - %(days)s))",
        days=timedelta(days=days),
    )


def test_website_is_gone(site, monkeypatch):
    """Only after two checks with a day between them: we could be without internet ourselves."""
    site.pages = {"/": NO_DOMAIN}
    for _ in range(2):
        site.check()
        assert site.state() == "unreachable"
    days_later(1)
    # The paid search did not open the website, so it changes nothing
    monkeypatch.setattr(menus, "ask_ai", lambda *_: "null")
    row = site.row()
    check(None, menus.from_web_search, name="Cafe A", restaurant=row)
    assert site.state() == "website_gone"
    site.check()
    assert site.state() == "website_gone" and menus.is_fresh(site.row())
    days_later(2)
    assert not menus.is_fresh(site.row())  # Google can know another website


@pytest.mark.parametrize("between", [500, "<p>Bienvenidos</p>"])
def test_website_was_gone_only_for_a_while(site, between):
    site.pages = {"/": NO_DOMAIN}
    site.check()
    days_later(1)
    site.pages = {"/": between}
    site.check()
    days_later(1)
    site.pages = {"/": NO_DOMAIN}
    site.check()
    assert site.state() == "unreachable"


def test_gone_website_works_again(site):
    site.pages = {"/": NO_DOMAIN}
    site.check()
    days_later(1)
    site.check()
    assert site.state() == "website_gone"
    site.pages = {"/": FOOD}
    site.check()
    assert site.state() == "ready" and "no_domain_since" not in site.row()["attributes"]


@pytest.mark.parametrize(
    "pages",
    [
        {"/": socket.gaierror(socket.EAI_AGAIN, "try again")},
        {"/": httpx.ConnectError("refused")},
        {"/": "<a href='/carta'>Carta</a>", "/carta": NO_DOMAIN},  # only a dead link
    ],
)
def test_other_errors_are_not_a_gone_website(site, pages):
    site.pages = pages
    site.check()
    days_later(3)
    site.check()
    assert site.state() == "unreachable"


@pytest.mark.parametrize(("google", "state"), [(503, "unreachable"), (NO_DOMAIN, "website_gone")])
def test_gone_website_but_google_knows_another(site, monkeypatch, google, state):
    monkeypatch.setattr(maps, "details", lambda _: {"websiteUri": f"{SITE}/google"})
    site.pages = {"/": NO_DOMAIN, "/google": google}
    for _ in range(2):
        check("G", name="Cafe A", restaurant=site.row())
        days_later(1)
    assert site.state() == state


def test_gone_website_waits_for_a_new_one(site):
    overture_file(("Gone", 39.4, -0.3, '["https://a.example/gone"]'))
    restaurants.import_overture()
    site.pages = {"/gone": NO_DOMAIN, "/moved": FOOD}
    assert read_menus("Valencia")[0] == "Gone: the website is down, run this again later"
    days_later(1)
    assert read_menus("Valencia")[0] == "Gone: the website does not exist any more"
    assert read_menus("Valencia") == ["nothing to read"]
    restaurants.import_overture()  # still the same website
    assert read_menus("Valencia") == ["nothing to read"]
    overture_file(("Gone", 39.4, -0.3, '["https://a.example/moved"]'))
    restaurants.import_overture()
    [row] = db.sql("SELECT * FROM restaurants WHERE name = 'Gone'")
    assert (row["state"], row["checked_at"]) == ("new", None) and "no_domain_since" not in row["attributes"]
    assert read_menus("Valencia")[0] == "Gone: 5 dishes"


def test_search_after_a_gone_website(site, monkeypatch):
    """flask read-menus does not ask Google, so the next search does."""
    overture_file(("Gone", 39.4, -0.3, '["https://a.example/gone"]'))
    restaurants.import_overture()
    site.pages = {"/gone": NO_DOMAIN, "/google": FOOD}
    read_menus("Valencia")
    days_later(1)
    read_menus("Valencia")
    days_later(2)  # not 1: the database's clock can be a bit ahead of ours
    [row] = db.sql("SELECT * FROM restaurants WHERE name = 'Gone'")
    assert row["state"] == "website_gone" and not menus.is_fresh(row)
    monkeypatch.setattr(maps, "details", lambda _: {"websiteUri": f"{SITE}/google"})
    assert len(check("G", name="Gone", restaurant=row)["dishes"]) == 5


def test_web_search_does_not_count_as_a_missing_domain(site, monkeypatch):
    monkeypatch.setattr(menus, "ask_ai", lambda *_: "null")
    check(None, menus.from_web_search, name="Cafe A", restaurant=site.row())
    assert site.state() == "no_menu" and "no_domain_since" not in site.row()["attributes"]


@pytest.mark.parametrize(
    ("pages", "state"),
    [({"/later": "<p>Bienvenidos</p>"}, "no_menu"), ({"/robots.txt": "User-agent: *\nDisallow: /later"}, "blocked")],
)
def test_places_without_a_menu_are_read_again(site, monkeypatch, pages, state):
    """Not every time: after 90 days, or when we find menus in a better way."""
    overture_file(("Later", 39.4, -0.3, '["https://a.example/later"]'))
    restaurants.import_overture()
    site.pages = pages
    lines = [f"Later: {state}", f"1 {state}"]
    assert read_menus("Valencia") == lines
    days_later(89)
    assert read_menus("Valencia") == ["nothing to read"]
    days_later(2)
    assert read_menus("Valencia") == lines
    assert read_menus("Valencia") == ["nothing to read"]
    db.sql("UPDATE restaurants SET attributes = attributes - 'check_version'")  # checked before we saved it
    assert read_menus("Valencia") == lines  # counts as the first version
    assert read_menus("Valencia") == ["nothing to read"]
    monkeypatch.setattr(menus, "CHECK_VERSION", menus.CHECK_VERSION + 1)
    assert read_menus("Valencia") == lines
    assert read_menus("Valencia") == ["nothing to read"]


@pytest.mark.parametrize("old", ["<p>Bienvenidos</p>", 503])
def test_new_website_is_read(site, old):
    overture_file(("Moved", 39.4, -0.3, '["https://a.example/old"]'))
    restaurants.import_overture()
    site.pages = {"/old": old, "/new": FOOD}
    read_menus("Valencia")
    overture_file(("Moved", 39.4, -0.3, '["https://a.example/new"]'))
    restaurants.import_overture()
    assert db.sql("SELECT state FROM restaurants WHERE name = 'Moved'") == [{"state": "new"}]
    assert read_menus("Valencia")[0] == "Moved: 5 dishes"


def test_our_website_wins(site, monkeypatch, tmp_path):
    """The menu of the wrong website goes away, and the next import does not bring it back."""
    wrong = '["https://a.example/wrong"]'
    overture_file(("Fuji", 39.4, -0.3, wrong), ("Fuji", 39.4, -0.3, wrong), ("Other", 39.5, -0.3, wrong))  # Fuji twice
    restaurants.import_overture()
    site.pages = {"/wrong": FOOD, "/right": "<p>Ramen 12,00</p><p>Gyoza 6,50</p>"}
    read_menus("Valencia")

    def fuji():
        [row] = db.sql("SELECT * FROM restaurants WHERE name = 'Fuji'")
        return row["website"], row["state"], len(menus.load(row)["dishes"])

    assert fuji() == ("https://a.example/wrong", "ready", 5)
    ours = tmp_path / "websites.csv"
    monkeypatch.setattr(overture, "WEBSITES", ours)
    ours.write_text("overture_id,website,note\no2,,not theirs\n")
    for _ in range(2):
        restaurants.import_overture()
        assert fuji() == (None, "no_website", 0) and read_menus("Valencia") == ["nothing to read"]
    ours.write_text("overture_id,website,note\no2,https://a.example/right,\n")
    restaurants.import_overture()
    assert read_menus("Valencia")[0] == "Fuji: 2 dishes"
    assert restaurants.import_overture()["new website"] == 0 and fuji() == ("https://a.example/right", "ready", 2)
    assert db.sql("SELECT state FROM restaurants WHERE name = 'Other'") == [{"state": "ready"}]


def test_down_websites_wait_for_the_new_ones(site, monkeypatch):
    page = '["https://a.example/{}"]'
    overture_file(("Down", 39.40, -0.3, page.format("down")), ("Next", 39.41, -0.3, page.format("next")))
    restaurants.import_overture()
    site.pages = {"/down": 503, "/next": FOOD}
    monkeypatch.setattr(main, "MAX_WORKERS", 1)

    def run():
        return read_menus("Valencia", "--limit", "1")[0]

    down = "Down: the website is down, run this again later"
    assert [run(), run(), run()] == [down, "Next: 5 dishes", down]
    site.pages["/down"] = FOOD.replace("Sopa", "Crema")
    assert run() == "Down: 5 dishes"


@pytest.mark.parametrize(
    ("diet", "allergens", "stays"),
    [
        ("gluten free", ["gluten"], False),
        *[("vegan", [one], False) for one in ("milk", "eggs", "fish", "crustaceans", "molluscs")],
        *[("vegetarian", [one], False) for one in ("fish", "crustaceans", "molluscs")],
        ("vegetarian", ["milk", "eggs"], True),
        ("dairy free", ["milk"], False),
        ("lactose free", ["milk"], True),  # lactose free milk
        ("vegan", ["gluten"], True),
        ("vegan", None, True),
    ],
)
def test_diet_against_allergens(diet, allergens, stays):
    assert menus.without_conflicts([diet], allergens) == ([diet] if stays else [])
    assert menus.without_conflicts(None, allergens) is None


def test_saved_dish_loses_a_wrong_diet():
    save_menu("A", {"name": "Cheese", "diets": ["vegan", "gluten free"], "allergens": ["milk"]})
    assert db.sql("SELECT diets, allergens FROM dishes") == [{"diets": ["gluten free"], "allergens": ["milk"]}]


def test_delivery_and_catering_are_not_opened(site):
    delivery, docs = "https://www.just-eat.es/menu", "https://docs.google.com/menu"
    links = [delivery, "/catering/menu.pdf", docs]
    site.pages = {"/": "".join(f"<a href='{link}'>Carta</a>" for link in links), "/menu": FOOD}
    site.check()
    assert site.asked.count("/menu") == 1 and "/catering/menu.pdf" not in site.asked
    assert [row["url"] for row in site.saved()["menus"]] == [docs]


def test_catering_pdf_on_the_page_is_not_opened(site):
    site.pages = {"/": "<a href='/catering.pdf'>Menu</a>"}
    site.check()
    assert "/catering.pdf" not in site.asked


def test_saved_delivery_link_is_not_opened(site):
    """Also links that don't come from the website: saved ones, Google's, the web search's."""
    links = ["https://glovoapp.com/a", "https://www.ubereats.com/b", "https://deliveroo.co.uk/c"]
    menu = menus.load(None)
    assert menus.read_all(place("A"), menu, lambda *_: iter([("web search", links)])) is None and not site.asked


def test_delivery_links_take_no_place_of_a_menu():
    links = [f"https://just-eat.es/menu/{i}" for i in range(4)] + [f"{SITE}/carta"]
    html = "".join(f"<a href='{link}'>Carta</a>" for link in links).encode()
    assert menus.menus_on(html, SITE, place("A")) == [f"{SITE}/carta"]


def menu_of(*titles, price=None, key=None):
    return {"hash": key, "dishes": [dish(title, price).model_dump() for title in titles]}


BIG = ("Sopa", "Paella", "Tortilla", "Pollo", "Flan", "Gazpacho")


def test_bigger_menu_stays():
    small, big, other = menu_of("SÓPA!", "paella"), menu_of(*BIG), menu_of("Tarta")
    assert menus.without_same_menus([small, other, big]) == [other, big]
    assert menus.without_same_menus([big, small]) == [big]
    more = menu_of(*BIG, "Tarta")  # most of its dishes are in big, but it has more
    assert menus.without_same_menus([big, more]) == [more]
    twin = menu_of(*BIG)
    assert menus.without_same_menus([big, twin])[0] is big
    empty = menu_of()
    assert menus.without_same_menus([empty, big]) == [empty, big]
    small, big = menu_of(*BIG[:5], price=5), menu_of(*BIG, price=5)
    assert menus.without_same_menus([small, big]) == [big]


@pytest.mark.parametrize(("price", "left"), [(14, 2), (None, 1)])
def test_set_lunch_with_its_own_price_is_kept(price, left):
    lunch = menu_of(*BIG[:4], price=5)
    lunch["dishes"].append(dish("Menú del día", price).model_dump())
    assert len(menus.without_same_menus([lunch, menu_of(*BIG, price=5)])) == left


def test_priced_menu_is_kept_next_to_a_big_one_without_prices():
    small, big = menu_of("Sopa", "Paella", price=5), menu_of(*BIG)
    assert menus.without_same_menus([small, big]) == [small, big]


@pytest.mark.parametrize(("shared", "left"), [(79, 2), (80, 1)])
def test_shared_names(shared, left):
    one = menu_of(*(f"Dish {i}" for i in range(shared)), *(f"Own {i}" for i in range(100 - shared)))
    other = menu_of(*(f"Dish {i}" for i in range(101)))
    assert len(menus.without_same_menus([one, other])) == left


def test_part_of_a_menu_is_not_saved(site):
    site.pages = {
        "/": "<a href='/menu-postres'>Postres</a><a href='/carta'>Carta</a>",
        "/menu-postres": "<p>Flan 4,50</p>",
        "/carta": FOOD,
    }
    site.check()
    assert [row["url"] for row in site.saved()["menus"]] == [f"{SITE}/carta"]


def branch(site, where="Valencia"):
    """Checks another restaurant with the same website. Returns its row."""
    row = add_restaurant("B", website=f"{SITE}/", where=where)
    db.sql("DELETE FROM restaurant_sources")
    check(None, name="Cafe B", city=city(where), restaurant=row)
    return restaurants.get(row["id"])


def test_same_address_is_copied(site):
    site.pages = {"/": FOOD}
    site.check()
    site.pages["/"] = FOOD.replace("Sopa 5,50", "Sopa 5,60")  # the page changes on every load
    copy = menus.load(branch(site))
    assert len(site.read) == 1 and names(copy) == names(site.saved())
    assert copy["menus"][0]["hash"] != site.saved()["menus"][0]["hash"]  # of this page's own text


def test_own_changed_page_is_read_again(site):
    site.pages = {"/": FOOD}
    site.check()
    site.pages["/"] = FOOD.replace("Sopa 5,50", "Sopa 5,60")
    site.check()
    assert len(site.read) == 2


def test_old_copy_of_the_address_is_not_used(site):
    site.pages = {"/": FOOD}
    site.check()
    db.sql("UPDATE menus SET created_at = now() - interval '2 days'")
    site.pages["/"] = FOOD.replace("Sopa 5,50", "Sopa 5,60")
    branch(site)
    assert len(site.read) == 2


def test_same_text_is_preferred_to_the_same_address():
    for google_id, url, key in (("A", SITE, "other"), ("B", f"{SITE}/b", "same")):
        row = add_restaurant(google_id, name=google_id)
        with db.pool().connection() as conn:
            menu = {"url": url, "hash": key, "version": menus.MENU_VERSION, "dishes": [dish(google_id, 1).model_dump()]}
            menus.add_menu(conn, row["id"], menu)
    assert menus.saved_copy("same", SITE, None)["name"] == "B"


@pytest.mark.parametrize(("where", "reads"), [("Valencia", 1), ("Madrid", 2)])
def test_not_a_menu_is_shared_in_the_city(site, where, reads):
    site.pages = {"/": "<p>Bienvenidos</p>"}
    site.check()
    other = branch(site, where)
    assert len(site.read) == reads and other["state"] == "no_menu"
    assert menus.load(other)["not_menus"] == site.saved()["not_menus"]


@pytest.mark.parametrize(
    ("urls", "texts"),
    [((SITE, SITE), ("one", "two")), ((SITE, f"{SITE}/b"), ("one", "one"))],  # same address, or same text
)
def test_branches_at_the_same_moment_ask_once(site, monkeypatch, urls, texts):
    ask, release, asked, waiting = menus.ask_ai, threading.Event(), [], []

    def ai(agent, prompt):
        asked.append(prompt)
        release.wait(5)
        return ask(agent, prompt)

    class Reading(dict):
        def setdefault(self, key, value):
            waiting.append(key)
            return super().setdefault(key, value)

    monkeypatch.setattr(menus, "ask_ai", ai)
    monkeypatch.setattr(menus, "reading", Reading())
    cafe = place("A")
    pages = [
        {"url": url, "text": f"Sopa 5,50\n{text}", "files": [], "down": False}
        for url, text in zip(urls, texts, strict=True)
    ]
    with ThreadPoolExecutor(2) as threads:
        try:
            first = threads.submit(menus.read_menu, pages[0], (), cafe)
            until(lambda: asked)
            second = threads.submit(menus.read_menu, pages[1], (), cafe)
            until(lambda: len(waiting) > len(set(waiting)))  # the second one waits for the first
        finally:
            release.set()
    assert len(asked) == 1 and first.result()["dishes"] == second.result()["dishes"]


def links_to(*paths):
    return "".join(f"<a href='{path}'>Carta</a>" for path in paths)


def urls(site):
    return [row["url"].removeprefix(SITE) for row in site.saved()["menus"]]


def test_links_on_a_hub_page_are_followed(site):
    """/carta only links to the menus. Those links are followed once, also when we know the page is not a menu."""
    site.pages = {
        "/": links_to("/carta"),
        "/carta": "<p>Elige</p>" + links_to("/carta/comidas", "/carta/menu-grupos", "/carta/", "/en/carta", "/carta"),
        "/carta/comidas": FOOD + links_to("/carta/otra"),
        "/carta/otra": "<p>Tarta 18,00</p>",
    }
    site.check()
    assert urls(site) == ["/carta/comidas"] and site.state() == "ready"
    assert not {"/carta/otra", "/carta/menu-grupos", "/carta/", "/en/carta"}.intersection(site.asked)
    read, site.asked[:] = list(site.read), []
    db.sql("DELETE FROM menus")  # the page is still known as not a menu
    site.check()
    assert "/carta/comidas" in site.asked and site.read == [*read, "Sopa"]


def test_links_of_links_are_not_followed(site):
    site.pages = {
        "/": links_to("/carta"),
        "/carta": links_to("/carta/a"),
        "/carta/a": links_to("/carta/b"),
        "/carta/b": FOOD,
    }
    site.check()
    assert "/carta/b" not in site.asked and site.state() == "no_menu"


def test_tiny_menu_stays_without_paying_google(site, monkeypatch):
    """Nothing better on the website. Google and the web search cost money."""
    asked = []
    monkeypatch.setattr(maps, "details", lambda _: asked.append(1))
    site.pages = {"/": "<p>Tarta 18,00</p>"}
    check("G", name="Cafe A", restaurant=site.row())
    assert names(site.saved()) == ["Tarta"] and site.state() == "ready" and not asked
    # A saved menu that the website no longer links does not come back, even if it still opens
    site.pages = {"/": links_to("/carta"), "/carta": "<p>Flan 4,50</p>", "/old": FOOD}
    with db.pool().connection() as conn:
        old = {"url": f"{SITE}/old", "hash": "h", "found_by": "website", "dishes": [dish("Old", 1).model_dump()]}
        menus.add_menu(conn, site.row()["id"], old)
    check("G", name="Cafe A", restaurant=site.row())
    assert names(site.saved()) == ["Flan"] and "/old" not in site.asked and not asked


def test_saved_search_link_after_a_tiny_menu_when_google_fails(site, monkeypatch):
    def fail(_):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(maps, "details", fail)
    with db.pool().connection() as conn:
        old = {"url": f"{SITE}/found", "hash": "h", "found_by": "web search", "dishes": []}
        menus.add_menu(conn, site.row()["id"], old)
    site.pages = {"/": "<p>Bienvenidos</p>", "/found": "<p>Tarta 18,00</p>"}
    db.sql("UPDATE restaurants SET website = NULL")
    check("G", name="Cafe A", restaurant=site.row())
    assert names(site.saved()) == ["Tarta"] and site.state() == "ready"


@pytest.mark.parametrize(("more", "expected"), [("<p>Tarta 18,00</p>", ["Flan", "Tarta"]), (FOOD, None)])
def test_tiny_menu_and_the_next_ones(site, more, expected):
    """The home page is the next group: a part of a bigger menu goes away, another menu is kept too."""
    site.pages = {"/": links_to("/carta") + more, "/carta": "<p>Flan 4,50</p>"}
    site.check()
    assert names(site.saved()) == (expected or ["Sopa", "Paella", "Tortilla", "Pollo", "Flan"])


def test_error_after_a_tiny_menu(site, monkeypatch):
    site.pages = {"/": links_to("/carta") + "<p>Tarta 18,00</p>", "/carta": "<p>Flan 4,50</p>"}
    ask = menus.ask_ai

    def ai(agent, prompt):
        if "Tarta" in prompt[0]:  # only the home page, the next group
            raise RuntimeError("bug")
        return ask(agent, prompt)

    monkeypatch.setattr(menus, "ask_ai", ai)
    assert site.check()["result"] == "read" and names(site.saved()) == ["Flan"]


def test_ai_limit_after_a_tiny_menu(site):
    """Or we would never look at this restaurant again."""
    site.pages = {"/": links_to("/carta"), "/carta": "<p>Flan 4,50</p>"}
    site.check()
    db.sql("UPDATE restaurants SET attributes = attributes || '{\"check_version\": 1}'")
    site.pages["/carta"] += links_to("/carta/comidas")
    site.pages["/carta/comidas"], site.broken = FOOD, "Sopa"
    with pytest.raises(LimitReached):
        site.check()
    assert site.state() == "failed" and names(site.saved()) == ["Flan"]
    assert site.row()["attributes"]["check_version"] == 1


def test_followed_links_of_another_branch(site):
    site.pages = {
        "/": links_to("/carta"),
        "/carta": links_to("/carta/madrid/es", "/carta/valencia/es"),
        "/carta/valencia/es": FOOD,
        "/carta/madrid/es": FOOD,
    }
    site.check()  # "valencia" looks like a language of /carta, but it is our city
    assert urls(site) == ["/carta/valencia/es"] and "/carta/madrid/es" not in site.asked


BEACH = ["/beach/carta/", "/beach/menu-dia-beach-nuevo/"]
CANOVAS = ["/carta-canovas.pdf"]
PAFFUTO = ["/carta-paffuto/", "/carta-paffutino/", "/menu-cortes/", "/menu-paffutino-lamburguesa/"]
MATCHA = ["/pages/menu-valencia", "/pages/menu", "/pages/menu-barcelona"]
LATINA = "/a-latina-en-alicante-y-valencia-nuestra-carta"


@pytest.mark.parametrize(
    ("name", "street", "links", "kept"),
    [
        (
            "La Barraquita Beach Club",
            "Camino del Canal, 91",
            [*BEACH, "/aragon/", "/aragon/carta/", "/aragon/carta/menu-dia-aragon-nuevo/"],
            BEACH,
        ),
        ("Ryukishin Cánovas", None, [*CANOVAS, "/carta-cortes.pdf", "/carta-gran-canaria.pdf"], CANOVAS),
        ("Paffuto Cortes", "Avenida Cortes Valencianas 17", [*PAFFUTO, "/menu-paffuto-aragon/"], PAFFUTO),
        (
            "Maison Matcha",
            "Calle Barcelona, 15",
            ["/pages/menu", "/pages/menu-valencia", "/pages/menu-madrid-le-ballet", "/pages/menu-malaga", MATCHA[2]],
            MATCHA,
        ),
        ("La Mona Restaurante", None, ["/carta", "/carta/valencia/es", "/carta/madrid/es"], None),
        ("Colombiapan Valencia", None, ["/carta", LATINA], [LATINA, "/carta"]),
        ("Casa Tapas", None, ["/carta-tapas", "/carta-postres"], ["/carta-tapas", "/carta-postres"]),
        ("Cafe", None, ["/menu-essen", "/menu-madrid", "/carta"], ["/menu-essen", "/carta"]),  # Essen is abroad
        ("Cafe", None, ["/madrid/carta", "/malaga/carta"], ["/madrid/carta", "/malaga/carta"]),  # never everything
    ],
)
def test_menus_of_other_branches(name, street, links, kept):
    for number, other in enumerate(("Calle Aragón 1", "Gran Vía de las Cortes", "Calle Canaria 2", None)):
        row = add_restaurant(str(number))
        db.sql(
            "UPDATE restaurants SET address = jsonb_build_object('street', %s::text) WHERE id = %s", other, row["id"]
        )
    where = {"name": name, "city": city(), "restaurant": {"address": {"street": street}}}
    result = menus.own_branch([SITE + link for link in links], where)
    assert result == [SITE + link for link in kept or ["/carta/valencia/es", "/carta"]]
    if kept is None:  # and then /carta is the same menu in another language
        html = links_to(*links).encode()
        assert menus.menus_on(html, SITE, where) == [f"{SITE}/carta/valencia/es"]


def test_other_branches_take_no_place_of_our_menu():
    html = links_to(*(f"/madrid/menu/{i}" for i in range(4)), "/menu/1").encode()
    assert menus.menus_on(html, SITE, place("A")) == [f"{SITE}/menu/1"]


@pytest.mark.parametrize("status", [404, 410])
@pytest.mark.parametrize(
    ("website", "home"),
    [
        ("/cafea/carta", "/cafea/"),  # our name in the address: the folder above
        ("/x/carta", None),  # not our name: we never go up
    ],
)
def test_page_not_found(site, status, website, home):
    site.pages = {website: status, "/cafea/": FOOD, "/": FOOD}
    db.sql("UPDATE restaurants SET website = %s", SITE + website)
    site.check()
    assert (site.state(), urls(site)) == (("ready", [home]) if home else ("no_menu", []))


@pytest.mark.parametrize(("status", "parent", "state"), [(403, FOOD, "no_menu"), (404, 503, "no_menu")])
def test_page_not_found_and_no_parent(site, status, parent, state):
    """Only for a missing page. If no parent opens, the first error counts."""
    site.pages = {"/cafea/carta": status, "/cafea/": parent, "/": parent}
    db.sql("UPDATE restaurants SET website = %s", f"{SITE}/cafea/carta")
    site.check()
    assert site.state() == state and ("/cafea/" in site.asked) == (status == 404)


def picture(name):
    return menus.BinaryContent(data=name.encode(), media_type="image/jpeg")


def too_long_above(monkeypatch, size):
    """An AI whose answer is too long for more than `size` lines and pictures together. Returns what it was asked."""
    asked = []

    def ai(agent, prompt):
        parts = [line for part in prompt for line in (part.splitlines() if isinstance(part, str) else [part.data])]
        asked.append(parts)
        if len(parts) > size:
            raise menus.OutputTokenLimitExceeded("too long")
        language = "es" if len(asked) > 2 else None
        return menus.Dishes(dishes=[dish(str(part), 1) for part in parts], language=language)

    monkeypatch.setattr(menus, "ask_ai", ai)
    return asked


@pytest.mark.parametrize(
    ("prompt", "asked"),
    [
        (["a\nb\nc\nd"], [["a", "b"], ["c", "d"]]),
        (["t", picture("1"), picture("2"), picture("3")], [["t", b"1", b"2"], [b"3"]]),
        (["t", picture("1")], [["t"], [b"1"]]),
    ],
)
def test_long_menu_is_read_in_halves(monkeypatch, prompt, asked):
    calls = too_long_above(monkeypatch, max(map(len, asked)))
    answer = menus.ask_reader(prompt)
    assert calls[1:] == asked and len(answer.dishes) == sum(map(len, asked)) and answer.language == "es"


@pytest.mark.parametrize(
    ("prompt", "calls"),
    [
        (["one line"], 1),
        ([picture("1")], 1),
        (["\n".join("abcdefgh")], 3),  # a half of a half is still too long: 4 parts at most
    ],
)
def test_long_menu_that_cannot_be_split(monkeypatch, prompt, calls):
    asked = too_long_above(monkeypatch, 0)
    with pytest.raises(menus.OutputTokenLimitExceeded):
        menus.ask_reader(prompt)
    assert len(asked) == calls


def test_long_menu_in_4_parts(monkeypatch):
    asked = too_long_above(monkeypatch, 2)
    answer = menus.ask_reader(["\n".join("abcdefgh")])
    assert [one.name for one in answer.dishes] == list("abcdefgh") and len(asked) == 7


def test_long_page_is_saved_whole(site, monkeypatch):
    ask = menus.ask_ai

    def ai(agent, prompt):
        if len(prompt[0].splitlines()) > 5:
            raise menus.OutputTokenLimitExceeded("too long")
        return ask(agent, prompt)

    monkeypatch.setattr(menus, "ask_ai", ai)
    site.pages = {"/": FOOD + FOOD.replace("Sopa", "Crema")}
    site.check()
    assert len(names(site.saved())) == 10


def test_tiny_menu_is_checked_again_after_a_better_way(site):
    """Only for that reason: after 90 days it is the job of flask refresh."""
    overture_file(
        ("Tiny", 39.4, -0.3, '["https://a.example/tiny"]'), ("Full", 39.5, -0.3, '["https://a.example/full"]')
    )
    restaurants.import_overture()
    site.pages = {"/tiny": "<p>Tarta 18,00</p>", "/full": FOOD}
    read_menus("Valencia")
    days_later(100)
    assert read_menus("Valencia") == ["nothing to read"]
    db.sql("UPDATE restaurants SET attributes = attributes || '{\"check_version\": 1}'")
    assert read_menus("Valencia") == ["Tiny: 1 dishes", "1 ready"]
    assert read_menus("Valencia") == ["nothing to read"]


@pytest.mark.parametrize(
    ("errors", "others_open", "tries", "read"),
    [
        ([503], True, 2, True),
        ([httpx.ReadTimeout("slow")], True, 2, True),
        ([503, 503], True, 2, False),
        ([404], True, 1, False),
        ([503], False, 1, False),  # nothing opens: the site is down
    ],
)
def test_slow_page_is_tried_again(site, monkeypatch, errors, others_open, tries, read):
    real, asked, left = menus.download, [], list(errors)

    def download(url):
        asked.append(url)
        if url.endswith("/carta") and left:
            site.pages["/carta"] = left.pop(0)
        else:
            site.pages["/carta"] = FOOD
        return real(url)

    monkeypatch.setattr(menus, "download", download)
    site.pages = {"/menu-postres": "<p>Tarta 18,00</p>" if others_open else 503}
    links = [f"{SITE}/carta", f"{SITE}/menu-postres"]
    found = menus.read_all(place("A"), menus.load(None), lambda *_: iter([("website", links)]))
    assert asked.count(links[0]) == tries
    assert (links[0] in [one["url"] for one in found or []]) == read
