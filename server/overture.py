"""The file with Overture's places, and how we compare names."""

import csv
import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urlsplit

FILE = Path(__file__).with_name("overture.db")
WEBSITES = Path(__file__).with_name("websites.csv")  # our corrections. Empty: Overture's is wrong, ours is not known
DELIVERY = "ubereats|glovoapp|just-eat|deliveroo"
DELIVERY_SITES = re.compile(rf"(^|\.)({DELIVERY})\.[a-z.]+$")
# Not the restaurant's own site. Menus there are missing, closed for robots or old.
OTHER_SITES = re.compile(
    r"(^|\.)(facebook|instagram|tiktok|twitter|x|youtube|linktr|wa|whatsapp|tripadvisor|google|goo|thefork|eltenedor"
    rf"|{DELIVERY})\.[a-z.]+$"
)


# Places whose menus we don't read by ourselves, by Overture's type. All kinds of bars are "alcoholic_beverage_venue"
SKIPPED_TYPES = {
    *("alcoholic_beverage_venue", "winery", "brewery", "lounge", "hookah_bar"),
    *("food_delivery_service", "caterer", "food_truck_stand"),
}
# But a bar that says it has food is not skipped
FOOD_NAMES = re.compile(
    r"restaur|tabern|tasca|gastro|bistr|arroce|asador|cocina|kitchen|grill|brasa|pizz|burger|tapa", re.I
)
# A name with only these words is not much of a name
GENERIC = re.compile(
    r"( (restaurant|restaurantes?|ristorante|trattoria|bar|cafe|cafeteria|coffee|pizzeria|pizza|bistrot?|tapas|taberna"
    r"|tasca|bodega|cerveceria|panaderia|pasteleria|heladeria|horchateria|hamburgueseria|burger|kebab|sushi|asador"
    r"|arroceria|grill|kitchen|cocina|comida|food|casa|menu|carta|home|inicio"
    r"|la|el|los|las|de|del|en|the|and|of|y|i))+ "
)
BETTING = re.compile(r"sportium|apuestas|codere|luckia", re.I)
# Some addresses in the city's border are of another town. These names are parts of the city
CITY_PARTS = {"Valencia": {"valencia", "el palmar", "poblados maritimos"}}


def spaced(text: str) -> str:
    """ "Açaí-Bar" -> " acai bar ", to find whole words."""
    text = "".join(c for c in unicodedata.normalize("NFKD", text).casefold() if not unicodedata.combining(c))
    return f" {' '.join(re.findall(r'[^\W_]+', text))} "


def letters(text: str) -> str:
    """ "San Tommàso" -> "santommaso" """
    return spaced(text).replace(" ", "")


def is_generic(name: str) -> bool:
    """ "Restaurant" or "La Pizza": only says what kind of place it is."""
    return bool(GENERIC.fullmatch(spaced(name)))


def has_word(name: str, word: str) -> bool:
    """The word or its simple plural, in a text from spaced()."""
    word = spaced(word).strip()
    forms = [word, f"{word}s", f"{word}es", *([f"{word[:-1]}ies"] if word.endswith("y") else [])]
    return bool(word) and any(f" {form} " in name for form in forms)


def is_same(one: str, other: str, exact: bool) -> bool:
    """Next to each other, "Latte e Farina" is also "Latte e Farina Cucina Italiana"."""
    short, long = sorted((letters(one), letters(other)), key=len)
    return bool(short) and (short == long or (not exact and len(short) >= 5 and short in long))


def own_site(urls: list[str]) -> str | None:
    """The first one that is not a social network or a delivery app."""
    for url in urls:
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and parts.hostname and not OTHER_SITES.search(parts.hostname):
            return urldefrag(url.strip()).url
    return None


def is_wanted(place: dict[str, Any]) -> bool:
    """No bars and pubs without a website: mostly small ones, without a menu we could read. Tapas bars stay."""
    town, parts = (place["address"] or {}).get("city"), CITY_PARTS.get(place["city"])
    if parts and town and spaced(town).strip() not in parts:
        return False
    is_bar = "alcoholic_beverage_venue" in place["hierarchy"]
    return not BETTING.search(f"{place['name']} {place['website']}") and (not is_bar or bool(place["website"]))


def is_worth_reading(place: dict[str, Any]) -> bool:
    """Not for small bars, delivery and catering. They stay in the database, and a search can still read their menus."""
    return SKIPPED_TYPES.isdisjoint(place["hierarchy"]) or bool(FOOD_NAMES.search(place["name"]))


def read() -> list[dict[str, Any]]:
    """Open places that we want, always in the same order, but those with a website from us first."""
    with WEBSITES.open(encoding="utf-8", newline="") as file:
        ours = {row["overture_id"]: row["website"] or None for row in csv.DictReader(file)}
    with closing(sqlite3.connect(f"{FILE.as_uri()}?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, name, city, address, lat, lng, websites, hierarchy FROM places "
            "WHERE coalesce(status, '') NOT LIKE '%closed%' ORDER BY id"
        )
        places = [
            dict(row)
            | {"address": json.loads(row["address"] or "null"), "website": own_site(json.loads(row["websites"]))}
            | {"hierarchy": json.loads(row["hierarchy"])}
            for row in rows
        ]
    places = [
        place | {"corrected": place["id"] in ours, "website": ours.get(place["id"], place["website"])}
        for place in places
        if is_wanted(place)
    ]
    return sorted(places, key=lambda place: not place["corrected"])
