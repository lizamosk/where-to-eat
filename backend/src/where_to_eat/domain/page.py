import hashlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from urllib.parse import unquote, urljoin, urlsplit

from where_to_eat.domain.listing import DELIVERY
from where_to_eat.domain.names import letters

MAX_FILES = 8
MENU_WORDS = re.compile(r"menu|menü|menú|carta|carte|karte|меню", re.I)
# Not the everyday menu: for groups, companies or holidays, or a list of allergens.
SIDE_MENU = re.compile(
    r"grupo|group|gruppi|empresa|navidad|navide[nñ]|nadal|christmas|festivit|nochebuena|nochevieja"
    r"|(?<![a-z])a[nñ]o[-_ ]?nuevo|(?:uno[-_ +]de|(?<!\d)1(?:[-_ +]de)?)[-_ +]enero"  # 1 January, not 21-enero
    r"|al[eé]rg|allerg",
    re.I,
)
# We don't read lists of drinks, but "comidas y bebidas" is a menu
DRINKS = re.compile(
    r"(?<![a-z])(vinos?|vins|wines?|winelist|bebidas?|begudes|drinks?|beverages?|c[oó]cteles|cocteler[ií]a|cocktails?"
    r"|cervezas?|beers?|licores)(?![a-z])"
)
FOOD = re.compile(r"comidas?|food|platos|tapas|almuerzos?|brunch|cenas?|postres|(^|[^a-z])(y|i|and|e)([^a-z]|$)|&")
DISH_WORDS = (
    "platos|plats|cocina|cuina|tapas|pizzas?|paellas?|arroces|hamburguesas|bocadillos|desayunos?|brunch|comidas?|food"
)
# Links to dishes on sites that never say "menu"
DISHES = re.compile(
    rf"(?<![a-z])({DISH_WORDS}|especialidades|entrantes|raciones|pastas?|burgers|postres|pasteles|tartas|dishes"
    r"|productos|products)(?![a-z])",
    re.I,
)
CONTACT = re.compile(r"conta[ck]t|legal|aviso|ubicaci|d[oó]nde|locali[zs]|reserv|privac|restaurantes|locales", re.I)
MAX_CONTACTS = 5
PICTURE = (".jpg", ".jpeg", ".png", ".webp")
GAMBLING = re.compile(
    r"\b(?:casinos?|slots?|jackpot|poker|ruleta|tragaperras|apuestas|betting|spins|gokken|togel|toto|gacor|judi|situs"
    r"|bandar|maxwin)\b|สล็อต|บาคาร่า|พนัน|หวย",
    re.I,
)
RESTAURANT = re.compile(
    rf"\b(?:{DISH_WORDS}|plato|hamburguesa|bocadillo|restaurantes?|restaurants?|men[uú]s?|carta|reserv(?:as?|ar)|chef"
    r"|cafeter[ií]a|sushi|cervezas?|kitchen)\b",
    re.I,
)
DOMAIN_FOR_SALE = re.compile(
    r"\bdomain (?:is )?for sale|\bbid on the domain|\btraspasa este dominio|\bbusca tu dominio|\bp[aá]gina de parking",
    re.I,
)
DELIVERY_SITES = re.compile(rf"(^|\.)({DELIVERY})\.[a-z.]+$")
# In an address: /es/carta, carta-en.pdf
LANGUAGE = re.compile(
    r"(?<![a-z])(es|en|ca|va|val|fr|de|it|pt|nl|ru|eng|esp|english|ingles|spanish|espanol|castellano|valencia|catala"
    r"|french|frances|german|aleman|italian|italiano)(?![a-z])",
    re.I,
)
# Only from the first digit of a number: from every digit, a very long one takes hours
PRICE = re.compile(r"(?<!\d)\d+(?:[.,]\d{1,2}\b|\s*€)|[€$£]\s*\d+")


@dataclass(frozen=True, slots=True)
class Link:
    url: str  # absolute, without the part after #
    text: str = ""


@dataclass(frozen=True, slots=True)
class FileLink:
    """A picture, or something on the page that can be a PDF."""

    url: str
    title: str
    is_picture: bool


@dataclass(frozen=True, slots=True)
class File:
    kind: str  # content type
    body: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class Page:
    url: str  # after redirects
    text: str
    links: tuple[Link, ...] = ()
    files: tuple[FileLink, ...] = ()


def is_taken_over(text: str) -> bool:
    """The restaurant has lost its domain. A real site can have hidden spam, but it says more about food."""
    gambling = len(GAMBLING.findall(text))
    is_casino = gambling >= 10 and gambling >= 10 * len(RESTAURANT.findall(text))
    return is_casino or bool(DOMAIN_FOR_SALE.search(text))


def path_of(url: str) -> str:
    return unquote(urlsplit(url).path)


def is_side_menu(url: str) -> bool:
    """Some sites name the menu only in the query. Not the host: grupogomez.es is a normal restaurant."""
    parts = urlsplit(url)
    return bool(SIDE_MENU.search(unquote(f"{parts.path}?{parts.query}")))


def is_not_a_menu_link(url: str) -> bool:
    return bool(DELIVERY_SITES.search(urlsplit(url).hostname or "")) or "catering" in path_of(url).lower()


def is_translation(url: str, others: Iterable[str]) -> bool:
    """/es/carta and /en/menu are the same menu, but /carta and /menu are two."""
    languages, same = _language_of(url)
    return any(same == other and languages != spoken for spoken, other in map(_language_of, others))


def _language_of(url: str) -> tuple[set[str], str]:
    address = unquote(url.split("://", 1)[1].partition("/")[2]).lower()
    address = re.sub(r"(?<=uploads/)\d{4}/\d{2}/", "", address)  # when it was uploaded, not which menu it is
    languages = {match.group().lower() for match in LANGUAGE.finditer(address)}
    return languages, re.sub(r"[^a-z0-9]+", " ", MENU_WORDS.sub("menu", LANGUAGE.sub("", address))).strip()


def _domain(url: str) -> str:
    """https://carta.cafe.es/x -> cafe.es"""
    return ".".join((urlsplit(url).hostname or "").split(".")[-2:])


def _only_drinks(words: str) -> bool:
    return bool(DRINKS.search(words.lower())) and not FOOD.search(words.lower())


def parents(url: str, name: str) -> list[str]:
    """/san-tommaso/home/contact -> /san-tommaso/home/, /san-tommaso/.
    Only with this restaurant's name in the address, so we never go up to instagram.com.
    """
    folders = urlsplit(url).path.strip("/").split("/")
    paths = ["/".join(["", *folders[:count], ""]) for count in range(len(folders) - 1, 0, -1)] + ["/"]
    pages = [urljoin(url, path) for path in paths]
    return [page for page in pages if page != url and letters(name) and letters(name) in letters(page)][:3]


def menu_links(page: Page) -> list[str]:
    scores: dict[str, int] = {}
    for link in page.links:
        if _only_drinks(f"{path_of(link.url)} {link.text}") or is_not_a_menu_link(link.url):
            continue
        # "GramMenu" is a link to the company that made the website, "Menú" can be on another site
        if path_of(link.url) in ("", "/") and _domain(link.url) != _domain(page.url):
            score = 2 * bool(re.search(rf"\b({MENU_WORDS.pattern})", link.text, re.I))
        else:
            is_same_host = urlsplit(link.url).netloc == urlsplit(page.url).netloc  # then it says nothing new
            address = link.url.split("://", 1)[1].partition("/")[2] if is_same_host else link.url
            score = 2 * bool(MENU_WORDS.search(link.text)) + bool(MENU_WORDS.search(address))
        if score:
            scores[link.url] = max(score + link.url.lower().endswith(".pdf"), scores.get(link.url, 0))
    return sorted(scores, key=lambda url: (is_side_menu(url), -scores[url]))


def contact_links(page: Page) -> list[str]:
    """Where a website shows its phone, if not on its home page."""
    links = [
        link.url
        for link in page.links
        if CONTACT.search(f"{path_of(link.url)} {link.text}") and _domain(link.url) == _domain(page.url)
    ]
    return list(dict.fromkeys(links))[:MAX_CONTACTS]


def food_links(page: Page) -> list[str]:
    """/pizzas, "Nuestros platos": for a page that is not a menu."""
    return [
        link.url
        for link in page.links
        if DISHES.search(f"{path_of(link.url)} {link.text}")
        and _domain(link.url) == _domain(page.url)
        and not path_of(link.url).lower().endswith(PICTURE)
        and not is_not_a_menu_link(link.url)
    ]


def menu_files(page: Page) -> list[str]:
    """PDFs and pictures, names like "menu" first. Nothing if the page text already has prices."""
    if len(PRICE.findall(page.text)) >= 5:
        return []
    files: dict[str, bool] = {}
    for file in page.files:
        path = urlsplit(file.url).path.lower()
        is_file = file.is_picture or path.endswith((".pdf", *PICTURE))
        if not is_file or "logo" in path or "/flags/" in path or path.endswith((".svg", ".gif")):
            continue
        words = f"{path.rsplit('/', 1)[-1]} {file.title}"
        if _only_drinks(words) or is_not_a_menu_link(file.url):
            continue
        files[file.url] = files.get(file.url, False) or bool(MENU_WORDS.search(words))
    return sorted(files, key=lambda url: not files[url])[:MAX_FILES]


@dataclass(frozen=True, slots=True)
class Candidate:
    url: str  # as we asked for it
    text: str = ""
    files: tuple[File, ...] = ()
    links: tuple[str, ...] = ()
    is_incomplete: bool = False  # a file did not open now, maybe it is the menu

    @property
    def hash(self) -> str:
        parts = [_menu_part(self.text).encode(), *(file.body for file in self.files)]
        return hashlib.sha256(b"".join(parts)).hexdigest()


def _menu_part(text: str) -> str:
    """From the first dish to the last price, if the page has prices. Outside are opening hours, news, cookies..."""
    lines = text.splitlines()
    prices = [i for i, line in enumerate(lines) if PRICE.search(line)]
    if len(prices) < 5:
        return text
    return "\n".join(lines[max(0, prices[0] - 3) : prices[-1] + 2])


def without_repeated_files(pages: Sequence[Candidate]) -> list[Candidate]:
    """The same PDF is often on several pages: only the first page keeps it. No page if nothing is left of it."""
    seen: set[bytes] = set()
    result: list[Candidate] = []
    for page in pages:
        new = {hashlib.sha256(file.body).digest(): file for file in page.files}
        files = tuple(file for digest, file in new.items() if digest not in seen)
        seen.update(new)
        if files or page.text or not page.files:
            result.append(replace(page, files=files))
    return result
