from copy import deepcopy
from time import perf_counter

import pytest

from tests.fakes import SITE, links_to
from where_to_eat.adapters.websites import parse_page
from where_to_eat.domain.branches import Branch
from where_to_eat.domain.page import (
    Candidate,
    File,
    food_links,
    is_side_menu,
    is_taken_over,
    menu_files,
    menu_links,
    parents,
    without_repeated_files,
)

SPAIN = ("Valencia", "Madrid", "Malaga", "Barcelona", "Alicante")
STREETS = ("Calle Aragón 1", "Gran Vía de las Cortes", "Calle Canaria 2")


def branch(name="Cafe A", street=None):
    return Branch(name, "Valencia", street, SPAIN, STREETS)


def page(html, url=f"{SITE}/"):
    return parse_page(html.encode(), url)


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
        (["/menu-navidad"], ["/menu-navidad"]),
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
        ([*(f"https://just-eat.es/menu/{i}" for i in range(4)), "/carta"], ["/carta"]),  # delivery
        ([*(f"/madrid/menu/{i}" for i in range(4)), "/menu/1"], ["/menu/1"]),  # of another branch
        (["/carta", "/catering/menu.pdf"], ["/carta"]),
    ],
)
def test_menus_on_a_page(links, expected):
    assert sorted(branch().menus_on(page(links_to(*links)))) == sorted(SITE + link for link in expected)


@pytest.mark.parametrize(
    ("link", "text", "is_menu"),
    [
        ("https://web.gram-menu.com/?utm_source=menu", "GramMenu", False),  # who made the website
        ("https://carta.other.example/", "", False),
        ("https://carta.other.example/", "Ver menú", True),
        ("https://other.example/carta", "", True),
        ("https://carta.a.example/", "", True),  # our own site
        ("https://www.a.example/contact", "", False),
    ],
)
def test_link_to_another_site(link, text, is_menu):
    here = page(f"<a href='{link}'>{text}</a>", "https://www.a.example/")
    assert menu_links(here) == [link] * is_menu


def test_a_host_named_menu_does_not_make_every_link_a_menu():
    assert menu_links(page("<a href='/contact'>Us</a>", "https://carta.cafe.example/")) == []


def test_links_that_are_not_addresses():
    html = "<a href='mailto:menu@a.example'>Menu</a><a href='http://[menu'>Menu</a><a>Menu</a><a href='/menu#x'>M</a>"
    assert menu_links(page(html)) == [f"{SITE}/menu"]


def test_group_menus_come_after_the_everyday_menu():
    html = "<a href='/menu-grupos'>VER MENU</a><a href='/menu-navidad'>VER MENU</a><a href='/carta'>Carta</a>"
    links = menu_links(page(html))
    assert links[0] == f"{SITE}/carta" and len(links) == 3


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
    assert is_side_menu(url) == side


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
        (
            "La Mona Restaurante",
            None,
            ["/carta", "/carta/valencia/es", "/carta/madrid/es"],
            ["/carta/valencia/es", "/carta"],
        ),
        ("Colombiapan Valencia", None, ["/carta", LATINA], [LATINA, "/carta"]),
        ("Casa Tapas", None, ["/carta-tapas", "/carta-postres"], ["/carta-tapas", "/carta-postres"]),
        ("Cafe", None, ["/menu-essen", "/menu-madrid", "/carta"], ["/menu-essen", "/carta"]),  # Essen is abroad
        ("Cafe", None, ["/madrid/carta", "/malaga/carta"], ["/madrid/carta", "/malaga/carta"]),  # never everything
    ],
)
def test_menus_of_other_branches(name, street, links, kept):
    assert branch(name, street).own_links([SITE + link for link in links]) == [SITE + link for link in kept]


def test_our_city_is_not_a_language():
    html = links_to("/carta", "/carta/valencia/es", "/carta/madrid/es")
    assert branch("La Mona").menus_on(page(html)) == [f"{SITE}/carta/valencia/es"]


GROUP = "https://group.example"


@pytest.mark.parametrize(
    ("html", "url", "name", "expected"),
    [
        (
            "<a href='https://x.example/san-tommaso'>Us</a><a href='/santa-rita'>Web</a><a href='/san-tommaso'>Web</a>",
            f"{GROUP}/",
            "San Tommaso",
            f"{GROUP}/san-tommaso",
        ),
        (f"<a href='{GROUP}/san-tommaso'>Web</a>", "https://www.group.example/", "San Tommaso", f"{GROUP}/san-tommaso"),
        ("<a href='/san-tommaso'>Web</a>", f"{GROUP}/", "Other", None),
        ("<a href='/plain'>San Tommaso</a>", f"{GROUP}/plain", "San Tommaso", None),  # this page
        ("<a href='/missing'>San Tommàso</a>", f"{GROUP}/", "San Tommaso", f"{GROUP}/missing"),
    ],
)
def test_site_of_several_restaurants(html, url, name, expected):
    assert Branch(name, "Valencia").own_page(page(html, url)) == expected


def test_parents():
    deep = f"{GROUP}/san-tommaso/home/contact/"
    assert parents(deep, "San Tommaso") == [f"{GROUP}/san-tommaso/home/", f"{GROUP}/san-tommaso/"]
    assert parents("https://instagram.com/x/y", "San Tommaso") == []


def test_same_file_on_two_pages():
    def candidate(url, text, *bodies):
        return Candidate(url, text, tuple(File("application/pdf", body) for body in bodies))

    pages = [candidate("a", "A", b"1", b"1"), candidate("b", "B", b"1", b"2"), candidate("c", "", b"2")]
    pages.append(candidate("d", "", b"3"))
    before = deepcopy(pages)
    kept = [(one.url, [file.body for file in one.files]) for one in without_repeated_files(pages)]
    assert pages == before
    assert kept == [("a", [b"1"]), ("b", [b"2"]), ("d", [b"3"])]


def test_long_number_does_not_stop_the_worker():
    """A search for prices holds all threads."""
    started_at = perf_counter()
    menu_files(page("1" * 20_000))
    assert perf_counter() - started_at < 1


@pytest.mark.parametrize(
    ("link", "text", "is_food"),
    [
        ("/pizza", "", True),
        ("/x", "Nuestros platos", True),
        ("/categoria-producto/tartas/", "", True),
        ("/productos", "", True),
        ("/producto/camiseta", "", False),  # one of a shop
        ("/pizza.jpg", "", False),
        ("/contacto", "Contacto", False),
        ("https://other.example/pizza", "Pizza", False),
        ("/catering/platos", "", False),
    ],
)
def test_links_to_food(link, text, is_food):
    assert len(food_links(page(f"<a href='{link}'>{text}</a>"))) == is_food


def test_translation_of_a_page_without_a_menu():
    """/menu only says "download our menu". But never instead of another link, or if we have dishes."""
    tried = {f"{SITE}/menu"}
    assert branch().further_links([f"{SITE}/spanish-menu"], tried) == [f"{SITE}/spanish-menu"]
    assert branch().further_links([f"{SITE}/spanish-menu", f"{SITE}/carta/tapas"], tried) == [f"{SITE}/carta/tapas"]
    assert branch().further_links([f"{SITE}/spanish-menu"], tried, has_dishes=True) == []


@pytest.mark.parametrize(
    ("html", "files"),
    [
        (
            "<iframe src='https://docs.google.com/gview?embedded=true&#038;url=https://b.example/c.pdf'>",
            ["https://b.example/c.pdf"],
        ),
        ("<iframe src='https://docs.google.com/viewer?url=https://b.example/c.pdf'>", ["https://b.example/c.pdf"]),
        ("<iframe src='https://docs.google.com/gview'>", []),
        ("<img src='/small.jpg' data-uro-original='/big.jpg'>", [f"{SITE}/big.jpg"]),
        ("<img src='/res/flags/es.png'><img src='/a.jpg'>", [f"{SITE}/a.jpg"]),
    ],
)
def test_files_of_a_page(html, files):
    assert menu_files(page(html)) == files


def test_menu_in_a_frame():
    html = "<iframe src='https://cartadigital.example/cafe'></iframe><iframe src='https://maps.example/x'></iframe>"
    assert menu_links(page(html)) == ["https://cartadigital.example/cafe"]


@pytest.mark.parametrize(
    ("text", "taken"),
    [
        ("Situs Slot Gacor, Togel, Casino. " * 5, True),
        ("Mejores casinos online: apuestas y tragaperras. " * 5 + "Reservar", True),
        ("Bid on the domain cafe.example now", True),
        ("Se traspasa este dominio", True),
        ("Turrón de Casinos. " * 5, False),  # a town
        ("Carta: tapas, paella. Reservar mesa. " * 5 + "slot casino " * 10, False),  # spam on a real site
        ("", False),
    ],
)
def test_site_of_somebody_else(text, taken):
    assert is_taken_over(text) == taken
