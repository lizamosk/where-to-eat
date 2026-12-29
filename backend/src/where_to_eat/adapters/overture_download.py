"""Saves a city's food places from Overture Maps to a file. Needs the "overture" extra.

Takes about a minute. Running it again replaces the file with the newest monthly release.
"""

import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import Any

MAC_CERTIFICATES = "/etc/ssl/cert.pem"
if os.path.exists(MAC_CERTIFICATES):  # Python from python.org comes without certificates on a Mac
    os.environ.setdefault("SSL_CERT_FILE", MAC_CERTIFICATES)

import shapely
from overturemaps import core

MIN_CONFIDENCE = 0.95
# Any level of the hierarchy. No grocery shops and markets: they have no dishes.
FOOD = {"food_and_drink", "food_delivery_service", "caterer", "patisserie_cake_shop"}
# shortcut: one city, add a box and border ID for each new one
CITY = "Valencia"
BOX = (-0.44, 39.27, -0.26, 39.57)  # west, south, east, north
BORDER = "7b35ce25-d828-4202-b2d8-5c1f3b19e071"  # Overture division ID: the box also has other towns
# our name: Overture's name
ADDRESS = {"street": "freeform", "postcode": "postcode", "city": "locality", "country": "country"}

SCHEMA = """
CREATE TABLE places (
    id         TEXT PRIMARY KEY,  -- Overture ID
    city       TEXT NOT NULL,
    name       TEXT NOT NULL,
    hierarchy  TEXT NOT NULL,     -- JSON list, from general to specific
    websites   TEXT NOT NULL,     -- JSON list
    address    TEXT,              -- JSON: street, postcode, city, country
    lat        REAL NOT NULL,
    lng        REAL NOT NULL,
    status     TEXT               -- 'open', 'temporarily_closed' or empty
);
"""


class DownloadFailed(Exception):
    pass


def is_wanted(place: dict[str, Any]) -> bool:
    hierarchy = (place["taxonomy"] or {}).get("hierarchy") or []
    return (
        bool(FOOD.intersection(hierarchy))
        and (place["confidence"] or 0) > MIN_CONFIDENCE
        and place["operating_status"] != "permanently_closed"
        and bool((place["names"] or {}).get("primary"))
    )


def read(kind: str, release: str) -> Any:
    reader = core.record_batch_reader(kind, BOX, release=release)
    if reader is None:
        raise DownloadFailed(f"Overture did not answer for {kind}")
    return reader


def city_border(release: str) -> Any:
    for batch in read("division_area", release):
        for area in batch.select(["division_id", "class", "geometry"]).to_pylist():
            if area["division_id"] == BORDER and area["class"] == "land":
                return shapely.from_wkb(area["geometry"])
    raise DownloadFailed(f"No border for {CITY}: the division ID can change between releases")


def as_row(place: dict[str, Any], point: Any) -> tuple[Any, ...]:
    def to_json(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, default=str)

    address = (place["addresses"] or [{}])[0]
    return (
        place["id"],
        CITY,
        place["names"]["primary"],
        to_json(place["taxonomy"]["hierarchy"]),
        to_json(place["websites"] or []),
        to_json({key: address.get(source) for key, source in ADDRESS.items()}) if address else None,
        point.y,
        point.x,
        place["operating_status"],
    )


def download(file: Path) -> str:
    release = core.get_latest_release()
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(city_border, release)
        places = [place for batch in read("place", release) for place in batch.to_pylist() if is_wanted(place)]
        border = waiting.result()
    shapely.prepare(border)
    points = [(place, shapely.from_wkb(place["geometry"])) for place in places]
    rows = [as_row(place, point) for place, point in points if border.contains(point)]
    if not rows:
        raise DownloadFailed("No places found, the old ones stay")
    with closing(sqlite3.connect(file)) as conn, conn:
        conn.execute("DROP TABLE IF EXISTS places")  # an older file can have other columns
        conn.execute(SCHEMA)
        conn.executemany(f"INSERT INTO places VALUES ({', '.join('?' * len(rows[0]))})", rows)
    return f"{len(rows)} food places in {CITY}, Overture {release}, saved to {file}"
