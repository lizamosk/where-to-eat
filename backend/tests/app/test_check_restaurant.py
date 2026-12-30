import threading
from concurrent.futures import ThreadPoolExecutor

import httpx2
import pytest

from tests.fakes import FOOD, NO_DOMAIN, SITE, links_to, until
from where_to_eat.adapters.ai import AiError, AiLimitReached
from where_to_eat.adapters.postgres.locks import Locks
from where_to_eat.adapters.postgres.restaurants import StaleRestaurant
from where_to_eat.domain.dish import Dish

FOOD_NAMES = ["Sopa", "Paella", "Tortilla", "Pollo", "Flan"]


def test_several_menus(world):
    world.web.pages = {
        "/": links_to("/carta", "/menu-postres", "/menu-grupos"),
        "/carta": FOOD,
        "/menu-postres": "<p>Tarta 18,00</p>",
        "/menu-grupos": "<p>Grupo 30,00</p>",
    }
    cafe = world.add()
    assert world.check(cafe) == "READ" and world.checked(cafe) == "found"
    assert world.urls(cafe) == ["/carta", "/menu-postres"]
    assert world.dishes(cafe) == [*FOOD_NAMES, "Tarta"]
    first = world.get(cafe).menus[0]
    assert (first.language, first.dishes[0].price.cents) == ("es", 550)

    # Nothing changed: no AI. Then only the changed one is read, the other keeps its row
    assert world.check(cafe) == "UNCHANGED" and len(world.ai.read) == 2
    world.web.pages["/menu-postres"] = "<p>Helado 16,00</p>"
    assert world.check(cafe) == "READ" and len(world.ai.read) == 3
    assert world.dishes(cafe)[-1] == "Helado" and first in world.get(cafe).menus

    # A page that does not open now keeps its dishes. A link that is gone takes them away
    world.web.pages["/carta"] = 500
    world.check(cafe)
    assert "Sopa" in world.dishes(cafe)
    world.web.pages["/"] = links_to("/menu-postres")
    world.check(cafe)
    assert world.dishes(cafe) == ["Helado"] and len(world.ai.read) == 4  # only one dish: the home page is read too


def test_new_menu_on_a_known_site(world):
    world.web.pages = {"/": links_to("/carta"), "/carta": FOOD, "/menu-postres": "<p>Tarta 18,00</p>"}
    cafe = world.add()
    world.check(cafe)
    world.web.pages["/"] += links_to("/menu-postres")
    world.check(cafe)
    assert len(world.urls(cafe)) == 2 and len(world.ai.read) == 2


@pytest.mark.parametrize(
    ("currency", "city", "saved"),
    [("USD", "Valencia", False), ("SEK", "Stockholm", True), ("EUR", "Stockholm", True), (None, "Valencia", True)],
)
def test_menu_in_foreign_money(world, currency, city, saved):
    """An example menu in dollars is not saved, and not paid for twice."""
    world.ai.currency = currency
    world.web.pages = {"/": links_to("/carta"), "/carta": FOOD}
    cafe = world.add(city=city)
    world.check(cafe)
    assert (world.checked(cafe), len(world.urls(cafe))) == (("found", 1) if saved else ("no_menu", 0))
    read = list(world.ai.read)
    world.check(cafe)
    assert world.ai.read == read and read.count("Sopa") == 1


def test_ai_fails_on_one_menu(world):
    world.web.pages = {
        "/": links_to("/carta", "/menu-postres"),
        "/carta": FOOD,
        "/menu-postres": "<p>Tarta 18,00</p>",
    }
    world.ai.broken_by = "Tarta"
    cafe = world.add()
    assert world.check(cafe) == "READ" and world.dishes(cafe) == FOOD_NAMES
    world.web.pages["/carta"] = FOOD + "<p>Tarta 18,00</p>"
    with pytest.raises(AiLimitReached):
        world.check(cafe)
    assert world.checked(cafe) == "error" and world.dishes(cafe) == FOOD_NAMES


def test_only_the_menu_part_counts(world):
    """Another date or news outside of the dishes: no AI. A new dish or price: AI."""
    page = "<p>Hoy es {}</p><p>Abierto</p><p>Hola</p><p>Carta</p>" + FOOD + "<p>Llámanos</p><p>Visitas {}</p>"
    world.web.pages = {"/": page.format("lunes", 1)}
    cafe = world.add()
    world.check(cafe)
    for new, reads in (
        (page.format("martes", 2), 1),
        (page.format("martes", 2).replace("Flan 4,50", "Flan 4,90"), 2),
        (page.format("martes", 2).replace("<p>Flan", "<p>Ensalada</p><p>Flan"), 3),
    ):
        world.web.pages["/"] = new
        assert (world.check(cafe), len(world.ai.read)) == ("READ" if reads > 1 else "UNCHANGED", reads)


def test_page_without_dishes_is_paid_once(world):
    world.web.pages = {"/": "<p>Bienvenidos</p>"}
    cafe = world.add()
    for _ in range(2):
        world.check(cafe)
        assert world.checked(cafe) == "no_menu" and len(world.ai.read) == 1
    world.web.pages["/"] = FOOD
    world.check(cafe)
    assert world.checked(cafe) == "found" and len(world.ai.read) == 2


def test_translation_is_not_a_second_menu(world):
    english = "<p>Soup 5,50</p><p>Rice 14,00</p><p>Omelette 7,00</p><p>Chicken 11,50</p><p>Custard 4,50</p>"
    world.web.pages = {"/": links_to("/carta", "/tourist-menu"), "/carta": FOOD, "/tourist-menu": english}
    cafe = world.add()
    world.check(cafe)
    assert world.dishes(cafe) == FOOD_NAMES


def test_old_reading_is_read_again(world):
    world.web.pages = {"/": FOOD}
    cafe = world.add()
    world.check(cafe)
    world.sql("UPDATE menus SET reader_version = 0")
    assert world.check(cafe) == "READ" and len(world.ai.read) == 2 and world.get(cafe).menus[0].is_current


def test_failed_reading_keeps_old_dishes(world):
    cafe = world.add_with_menu("Cafe A", "Soup", website=None)
    world.web.pages = {"/carta": 500}
    before = world.get(cafe).last_check.started_at
    assert world.check(cafe) == "NOTHING_READ"
    after = world.get(cafe)
    assert (
        world.dishes(cafe) == ["Soup"] and world.checked(cafe) == "unreachable" and after.last_check.started_at > before
    )


NO = "User-agent: *\nDisallow: /carta\n"


@pytest.mark.parametrize(
    ("robots", "state"),
    [
        (404, "found"),
        ("", "found"),
        ("<html>Not found</html>", "found"),
        ("User-agent: other\nDisallow: /", "found"),
        (f"{NO}\nUser-agent: where-to-eat\nAllow: /", "found"),
        ("->/", "found"),
        (NO, "blocked"),
        ("User-agent: *\nDisallow: /*arta$", "blocked"),
        ("\ufeffUser-agent: *\nDisallow: /", "blocked"),
        (500, "unreachable"),  # we don't know, so we don't read
    ],
)
def test_robots(world, robots, state):
    world.web.pages = {"/": links_to("/carta"), "/carta": FOOD, "/robots.txt": robots}
    cafe = world.add()
    world.check(cafe)
    assert world.checked(cafe) == state and ("/carta" in world.web.asked) == (state == "found")
    if state != "unreachable":
        assert world.web.asked.count("/robots.txt") == 1


def test_robots_after_a_redirect(world):
    world.web.pages = {"/": "->/carta", "/carta": FOOD, "/robots.txt": NO}
    cafe = world.add()
    world.check(cafe)
    assert "/carta" not in world.web.asked and world.checked(cafe) == "blocked"


def test_blocked_site_keeps_old_dishes(world):
    cafe = world.add_with_menu("Cafe A", "Soup", url=f"{SITE}/carta")
    world.web.pages = {"/robots.txt": "User-agent: *\nDisallow: /"}
    world.check(cafe)
    assert world.checked(cafe) == "blocked" and world.dishes(cafe) == ["Soup"]


@pytest.mark.parametrize(
    ("page", "state"),
    [
        (500, "unreachable"),
        (429, "unreachable"),
        (httpx2.ConnectTimeout("slow"), "unreachable"),
        (httpx2.ConnectError("refused"), "unreachable"),
        (403, "blocked"),
        ("<p>Bienvenidos</p>", "no_menu"),
    ],
)
@pytest.mark.parametrize("path", ["/", "/carta"])
def test_website_is_down(world, path, page, state):
    """Down is not the same as "no menu": we try again soon, and it costs nothing."""
    world.web.pages = {"/": links_to("/carta"), path: page}
    cafe = world.add()
    world.check(cafe)
    assert world.checked(cafe) == state
    world.web.pages = {"/": FOOD}
    world.check(cafe)
    assert world.checked(cafe) == "found"


@pytest.mark.parametrize(
    ("path", "page", "state"),
    [
        ("/", 404, "page_missing"),
        ("/carta", 404, "no_menu"),
        ("/", NO_DOMAIN, "no_domain"),
        ("/carta", NO_DOMAIN, "unreachable"),
    ],
)
def test_broken_link(world, path, page, state):
    world.web.pages = {"/": links_to("/carta"), path: page}
    cafe = world.add()
    world.check(cafe)
    assert world.checked(cafe) == state and f"{SITE}{path}: " in world.get(cafe).last_check.error


@pytest.mark.parametrize(("picture", "state"), [(503, "unreachable"), (404, "no_menu")])
def test_menu_picture_is_down(world, picture, state):
    world.web.pages = {"/": "<p>Nuestra carta</p><img src='/carta.jpg'>", "/carta.jpg": picture}
    cafe = world.add()
    for _ in range(2):
        world.check(cafe)
        assert world.checked(cafe) == state and len(world.ai.read) == 1  # the same page is not paid again


def test_link_that_can_not_be_saved(world):
    world.web.pages = {"/": "<a href='/carta\0'>Carta</a>"}
    cafe = world.add()
    world.check(cafe)
    assert world.checked(cafe) == "no_menu"


@pytest.mark.parametrize("status", [404, 410])
@pytest.mark.parametrize(
    ("website", "home"),
    [
        ("/cafea/carta", "/cafea/"),  # our name in the address: the folder above
        ("/x/carta", None),  # not our name: we never go up
    ],
)
def test_page_not_found(world, status, website, home):
    world.web.pages = {website: status, "/cafea/": FOOD, "/": FOOD}
    cafe = world.add(website=SITE + website)
    world.check(cafe)
    assert (world.checked(cafe), world.urls(cafe)) == (("found", [home]) if home else ("page_missing", []))


@pytest.mark.parametrize(("status", "parent", "state"), [(403, FOOD, "blocked"), (404, 503, "page_missing")])
def test_page_not_found_and_no_parent(world, status, parent, state):
    """Only for a missing page. If no parent opens, the first error counts."""
    world.web.pages = {"/cafea/carta": status, "/cafea/": parent, "/": parent}
    cafe = world.add(website=f"{SITE}/cafea/carta")
    world.check(cafe)
    assert world.checked(cafe) == state and ("/cafea/" in world.web.asked) == (status == 404)


@pytest.mark.parametrize(
    ("first", "others_open", "tries", "is_read"),
    [
        ([503], True, 2, True),
        ([httpx2.ReadTimeout("slow")], True, 2, True),
        ([503, 503], True, 2, False),
        ([404], True, 1, False),
        ([503], False, 1, False),
    ],
)
def test_slow_page_is_tried_again(world, first, others_open, tries, is_read):
    left = list(first)
    world.web.pages = {
        "/": links_to("/carta", "/menu-postres"),
        "/carta": lambda: left.pop(0) if left else FOOD,
        "/menu-postres": "<p>Tarta 18,00</p>" if others_open else 503,
    }
    cafe = world.add()
    world.check(cafe)
    assert world.web.asked.count("/carta") == tries and ("/carta" in world.urls(cafe)) == is_read


def test_links_on_a_hub_page_are_followed(world):
    """/carta only links to the menus. Those links are followed once, also when we know the page is not a menu."""
    world.web.pages = {
        "/": links_to("/carta"),
        "/carta": "<p>Elige</p>" + links_to("/carta/comidas", "/carta/menu-grupos", "/carta/", "/en/carta", "/carta"),
        "/carta/comidas": FOOD + links_to("/carta/otra"),
        "/carta/otra": "<p>Tarta 18,00</p>",
    }
    cafe = world.add()
    world.check(cafe)
    assert world.urls(cafe) == ["/carta/comidas"] and world.checked(cafe) == "found"
    assert not {"/carta/otra", "/carta/menu-grupos", "/carta/", "/en/carta"}.intersection(world.web.asked)
    world.sql("UPDATE menus SET reader_version = 0")
    world.web.asked.clear()
    world.check(cafe)
    assert "/carta/comidas" in world.web.asked and world.ai.read.count("Sopa") == 2 and len(world.ai.read) == 3


def test_menu_without_the_word_menu(world):
    world.web.pages = {"/": "<p>Hola</p><a href='/pizzas'>Pizzas</a><a href='/blog'>Blog</a>", "/pizzas": FOOD}
    cafe = world.add()
    world.check(cafe)
    assert world.urls(cafe) == ["/pizzas"] and "/blog" not in world.web.asked


def test_site_that_is_a_casino_now(world):
    """It costs nothing, its links are not followed, and the menus of the restaurant stay."""
    casino = (
        "<p>Casino, slot, ruleta, jackpot</p>" * 5 + "<img src='/a.jpg'><a href='/pizza'>Pizza</a>" + links_to("/menu")
    )
    world.web.pages = {"/": casino, "/pizza": FOOD, "/menu": 503}
    new, known = world.add(), world.add_with_menu("Cafe B", "Soup", at=(39.5, -0.3))
    for cafe in (new, known):
        world.check(cafe)
        assert world.checked(cafe) == "no_menu" and "somebody else" in world.get(cafe).last_check.error
    assert world.ai.read == [] and world.dishes(known) == ["Soup"]
    assert not {"/a.jpg", "/pizza", "/menu"} & set(world.web.asked)


def test_links_of_links_are_not_followed(world):
    world.web.pages = {
        "/": links_to("/carta"),
        "/carta": links_to("/carta/a"),
        "/carta/a": links_to("/carta/b"),
        "/carta/b": FOOD,
    }
    cafe = world.add()
    world.check(cafe)
    assert "/carta/b" not in world.web.asked and world.checked(cafe) == "no_menu"


def test_followed_links_of_another_branch(world):
    world.web.pages = {
        "/": links_to("/carta"),
        "/carta": links_to("/carta/madrid/es", "/carta/valencia/es"),
        "/carta/valencia/es": FOOD,
        "/carta/madrid/es": FOOD,
    }
    cafe = world.add()
    world.check(cafe)  # "valencia" looks like a language of /carta, but it is our city
    assert world.urls(cafe) == ["/carta/valencia/es"] and "/carta/madrid/es" not in world.web.asked


def test_streets_of_the_city_tell_branches_apart(world):
    world.add("Other", website=None, at=(39.5, -0.3), street="Calle Aragón 1")
    world.web.pages = {"/": links_to("/beach/carta", "/aragon/carta"), "/beach/carta": FOOD, "/aragon/carta": FOOD}
    beach = world.add("La Barraquita Beach")
    world.check(beach)
    assert "/beach/carta" in world.web.asked and "/aragon/carta" not in world.web.asked


def test_site_of_several_restaurants(world):
    world.web.pages = {
        "/": "<a href='/santa-rita'>Web</a><a href='/cafe-a'>Web</a>",
        "/cafe-a": links_to("/carta"),
        "/carta": FOOD,
    }
    cafe = world.add()
    world.check(cafe)
    assert world.urls(cafe) == ["/carta"]


@pytest.mark.parametrize(("page", "state"), [(503, "unreachable"), (404, "no_menu")])
def test_page_of_our_branch_does_not_open(world, page, state):
    world.web.pages = {"/": "<p>Bienvenidos</p><a href='/cafe-a'>Web</a>", "/cafe-a": page}
    cafe = world.add()
    world.check(cafe)
    assert world.checked(cafe) == state


def test_menu_from_a_contact_page(world):
    world.web.pages = {"/cafe-a/": links_to("/carta"), "/cafe-a/home/contact/": "Call us", "/carta": FOOD}
    cafe = world.add(website=f"{SITE}/cafe-a/home/contact/")
    world.check(cafe)
    assert world.urls(cafe) == ["/carta"]


def test_delivery_and_catering_are_not_opened(world):
    links = ["https://www.just-eat.es/menu", "/catering/menu.pdf", "https://docs.google.com/menu"]
    world.web.pages = {"/": links_to(*links), "/menu": FOOD}
    cafe = world.add()
    world.check(cafe)
    assert world.web.asked.count("/menu") == 1 and "/catering/menu.pdf" not in world.web.asked
    assert world.urls(cafe) == ["https://docs.google.com/menu"]


def test_saved_delivery_link_is_not_opened(world):
    cafe = world.add_with_menu("Cafe A", "Soup", website=None, url="https://glovoapp.com/a")
    world.check(cafe)
    assert not world.web.asked and world.dishes(cafe) == ["Soup"]


@pytest.mark.parametrize(("more", "expected"), [("<p>Tarta 18,00</p>", ["Flan", "Tarta"]), (FOOD, FOOD_NAMES)])
def test_tiny_menu_and_the_next_ones(world, more, expected):
    """The home page is the next group: a part of a bigger menu goes away, another menu is kept too."""
    world.web.pages = {"/": links_to("/carta") + more, "/carta": "<p>Flan 4,50</p>"}
    cafe = world.add()
    world.check(cafe)
    assert world.dishes(cafe) == expected


def test_saved_menu_that_is_no_longer_linked(world):
    """It does not come back, even if it still opens and the new one is tiny."""
    cafe = world.add_with_menu("Cafe A", "Old", url=f"{SITE}/old")
    world.web.pages = {"/": links_to("/carta"), "/carta": "<p>Flan 4,50</p>", "/old": FOOD}
    world.check(cafe)
    assert world.dishes(cafe) == ["Flan"] and "/old" not in world.web.asked


def test_saved_address_when_the_website_has_no_menu(world):
    cafe = world.add_with_menu("Cafe A", "Old", url=f"{SITE}/found")
    world.web.pages = {"/": "<p>Bienvenidos</p>", "/found": "<p>Tarta 18,00</p>"}
    world.check(cafe)
    assert world.dishes(cafe) == ["Tarta"]


def test_ai_error_after_a_tiny_menu(world):
    world.web.pages = {"/": links_to("/carta") + "<p>Tarta 18,00</p>", "/carta": "<p>Flan 4,50</p>"}
    read = world.ai.read_lines
    world.ai.read_menu = lambda parts: httpx2.Response(400, json={"error": {}}) if "Tarta" in parts[0] else read(parts)
    cafe = world.add()
    assert world.check(cafe) == "READ" and world.dishes(cafe) == ["Flan"]


def test_ai_limit_after_a_tiny_menu(world):
    """Or we would never look at this restaurant again."""
    world.web.pages = {"/": links_to("/carta"), "/carta": "<p>Flan 4,50</p>"}
    cafe = world.add()
    world.check(cafe)
    world.web.pages["/carta"] += links_to("/carta/comidas")
    world.web.pages["/carta/comidas"], world.ai.broken_by = FOOD, "Sopa"
    with pytest.raises(AiLimitReached):
        world.check(cafe)
    assert world.checked(cafe) == "error" and world.dishes(cafe) == ["Flan"]


def test_same_menu_of_another_branch(world):
    world.web.pages = {"/": FOOD, "/?b": FOOD}
    one, two = world.add(), world.add("Cafe B", website=f"{SITE}/?b", at=(39.5, -0.3))
    assert (world.check(one), world.check(two)) == ("READ", "READ") and len(world.ai.read) == 1
    assert world.dishes(one) == world.dishes(two)


CHANGED = FOOD.replace("Sopa 5,50", "Sopa 5,60")


@pytest.mark.parametrize(("days", "reads"), [(0, 1), (2, 2)])
def test_same_address_is_trusted_for_a_day(world, days, reads):
    """Some pages change on every load."""
    world.web.pages = {"/": FOOD}
    one, two = world.add(), world.add("Cafe B", at=(39.5, -0.3))
    world.check(one)
    world.clock.later(days=days)
    world.web.pages["/"] = CHANGED
    world.check(two)
    assert len(world.ai.read) == reads and world.dishes(two) == FOOD_NAMES
    assert world.get(one).menus[0].page_hash != world.get(two).menus[0].page_hash


@pytest.mark.parametrize(("city", "reads"), [("Valencia", 1), ("Madrid", 2)])
def test_not_a_menu_is_shared_in_the_city(world, city, reads):
    world.web.pages = {"/": "<p>Bienvenidos</p>"}
    one, two = world.add(), world.add("Cafe B", at=(39.5, -0.3), city=city)
    world.check(one)
    world.check(two)
    assert len(world.ai.read) == reads and world.checked(two) == "no_menu"
    assert world.get(one).pages_without_menu == world.get(two).pages_without_menu


def at_once(world, *checks):
    """Starts them all. The AI answers only when the others wait for the one that asks it."""
    world.ai.gate = threading.Event()
    with ThreadPoolExecutor(len(checks)) as pool:
        jobs = [pool.submit(app.check_restaurant, key, 1) for app, key in checks]
        until(lambda: world.ai.menus and world.waiting() == len(checks) - 1)
        world.ai.gate.set()
    return sorted(job.result().outcome.name for job in jobs)


@pytest.mark.parametrize(
    "websites",
    [
        (f"{SITE}/", f"{SITE}/", f"{SITE}/"),
        (f"{SITE}/?1", "https://www.a.example/?2", "https://A.example/?3"),
    ],
)
def test_branches_at_the_same_moment_ask_once(world, websites):
    world.web.pages = dict.fromkeys(["/", "/?1", "/?2", "/?3"], FOOD)
    keys = [world.add(f"Cafe {i}", website=website, at=(39 + i, 0)) for i, website in enumerate(websites)]
    assert at_once(world, *[(world.app, key) for key in keys]) == ["READ"] * 3
    assert len(world.ai.menus) == 1 and all(world.dishes(key) == FOOD_NAMES for key in keys)


def test_two_servers_ask_once(world):
    world.web.pages = {"/": FOOD}
    one, two = world.add(), world.add("Cafe B", at=(39.5, -0.3))
    other = world.pod()
    try:
        assert at_once(world, (world.app, one), (other, two)) == ["READ", "READ"]
    finally:
        other.close()
    assert len(world.ai.menus) == 1 and world.dishes(one) == world.dishes(two) == FOOD_NAMES


def test_other_websites_do_not_wait(world):
    world.web.pages = {"/": FOOD, "/b": "<p>Tarta 18,00</p>"}
    one, two = world.add(), world.add("Cafe B", website="https://b.example/b", at=(39.5, -0.3))
    world.ai.gate = threading.Barrier(2)  # the AI answers only when both ask it
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(world.check, [one, two])) == ["READ", "READ"]


def test_changed_while_it_waited(world):
    """For another branch of the chain. The old website is not opened, and the AI is not paid."""
    world.web.pages = {"/": FOOD}
    cafe = world.add()
    with ThreadPoolExecutor(1) as pool:
        with Locks(world.database).hold("a.example"):
            check = pool.submit(world.check, cafe)
            until(lambda: world.waiting() == 1)
            world.import_places(("Cafe A", 39.4, ["https://b.example/"]))
        with pytest.raises(StaleRestaurant):
            check.result()
    assert (world.checked(cafe), world.web.asked) == (None, [])


def test_chosen_by_many_at_once(world):
    """Several pods choose the same restaurant: one checks it, the others don't wait for it."""
    world.web.pages = {"/": FOOD}
    cafe = world.add()
    world.ai.gate = threading.Event()
    with ThreadPoolExecutor(8) as pool:
        checks = [pool.submit(world.app.check_restaurant, cafe, 1) for _ in range(8)]
        until(lambda: world.ai.menus and sum(check.done() for check in checks) == 7)
        assert world.checked(cafe) == "running"
        world.ai.gate.set()
    refused = [isinstance(check.exception(), StaleRestaurant) for check in checks]
    assert sorted(refused) == [False] + [True] * 7
    assert len(world.ai.read) == 1 and world.dishes(cafe) == FOOD_NAMES


def test_ai_error_fails_the_check(world):
    world.web.pages = {"/": FOOD}
    world.ai.read_menu = lambda _: httpx2.Response(400, json={"error": {"message": "no", "code": 400}})
    cafe = world.add()
    with pytest.raises(AiError):
        world.check(cafe)
    assert world.checked(cafe) == "error"


def test_failed_check_keeps_the_pages_without_a_menu(world):
    world.web.pages = {"/": links_to("/carta", "/menu-cena"), "/carta": "<p>Bienvenidos</p>", "/menu-cena": FOOD}
    world.ai.broken_by = "Sopa"
    cafe = world.add()
    with pytest.raises(AiLimitReached):
        world.check(cafe)
    world.ai.broken_by = None
    world.check(cafe)
    assert world.ai.read.count("Bienvenidos") == 1 and world.dishes(cafe) == FOOD_NAMES


@pytest.mark.parametrize(
    "pages",
    [
        {"/": links_to("/menu-comida", "/menu-cena"), "/menu-comida": FOOD, "/menu-cena": FOOD},  # read together
        {"/": links_to("/carta") + "<p>Flan 4,50</p>", "/carta": "<p>Carta</p><p>Flan 4,50</p>"},  # one after another
    ],
)
def test_same_text_at_two_addresses(world, pages):
    world.web.pages = pages
    cafe = world.add()
    assert world.check(cafe) == "READ" and len(world.ai.read) == 1 and len(world.urls(cafe)) == 1


def test_same_text_and_the_ai_fails(world):
    world.web.pages = {"/": links_to("/menu-comida", "/menu-cena"), "/menu-comida": FOOD, "/menu-cena": FOOD}
    world.ai.broken_by = "Sopa"
    cafe = world.add()
    with pytest.raises(AiLimitReached):
        world.check(cafe)
    assert world.checked(cafe) == "error" and len(world.ai.read) == 1


@pytest.mark.parametrize(
    ("ours", "on_the_menu", "expected"),
    [
        ("Restaurant", "Ma Khin", "Ma Khin"),
        ("La Pizza", "Pizzería", "La Pizza"),
        ("La Taberna", None, "La Taberna"),
        ("Taberna Pepe", "Other", "Taberna Pepe"),
        ("Restaurante", "Cafe Next", "Restaurante"),  # we have Cafe Next at this place: the menu is saved anyway
    ],
)
def test_generic_name(world, ours, on_the_menu, expected):
    world.add("Café Next", website=None)
    world.web.pages, world.ai.restaurant_name = {"/": FOOD}, on_the_menu
    cafe = world.add(ours)
    world.check(cafe)
    assert (world.get(cafe).name, world.checked(cafe), len(world.dishes(cafe))) == (expected, "found", 5)


def test_dish_keeps_everything(world):
    dish = world.ai.dish("Queso", 4.5, currency="EUR", ingredients=["milk"], allergens=["milk"], diets=["gluten free"])
    world.ai.read_menu = lambda _: [dish]
    world.web.pages = {"/": "<p>Queso 4,50</p>"}
    cafe = world.add()
    world.check(cafe)
    [saved] = world.get(cafe).menus[0].dishes
    assert isinstance(saved, Dish) and (saved.ingredients, saved.price.cents) == (("milk",), 450)
    assert (saved.allergens, saved.diets) == ({"milk"}, {"gluten free"})
