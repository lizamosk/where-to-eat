import csv
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

import httpx2
lazy import shapely
lazy from overturemaps import core

from where_to_eat.domain.geography import Address, Coordinates
from where_to_eat.domain.listing import Listing, own_site, site_from_emails

CORRECTIONS = Path(__file__).with_name("overture_corrections.csv")  # empty: Overture's is wrong, ours is not known
MIN_CONFIDENCE = 0.95
# Any level of the hierarchy. No grocery shops and markets: they have no dishes.
FOOD = {"food_and_drink", "food_delivery_service", "caterer", "patisserie_cake_shop"}
# shortcut: one city, add a box and border ID for each new one
CITY = "Valencia"
BOX = (-0.44, 39.27, -0.26, 39.57)  # west, south, east, north
BORDER = "7b35ce25-d828-4202-b2d8-5c1f3b19e071"  # Overture division ID: the box also has other towns

type Record = dict[str, Any]
type ReadOverture = Callable[[str], Iterable[Record]]


class OvertureFailed(Exception):
    pass


def read_newest(kind: str) -> Iterator[Record]:
    """What the newest monthly release has in our box."""
    # The library asks only once per process which release is the newest
    release = httpx2.get(core.STAC_CATALOG_URL).raise_for_status().json()["latest"]
    reader = core.record_batch_reader(kind, BOX, release=release)
    if reader is None:
        raise OvertureFailed(f"Overture did not answer for {kind}")
    for batch in reader:
        yield from batch.to_pylist()


def read_places(read: ReadOverture, corrections: Path = CORRECTIONS) -> Iterator[Listing]:
    with corrections.open(encoding="utf-8", newline="") as lines:
        corrected = list(csv.DictReader(lines))
    excluded = {line["overture_id"] for line in corrected if line["excluded"]}
    websites = {line["overture_id"]: line["website"] or None for line in corrected}
    border = _city_border(read)
    for place in read("place"):
        if place["id"] in excluded:
            continue
        if is_open_food_place(place) and border.contains(point := shapely.from_wkb(place["geometry"])):
            yield _listing(place, Coordinates(point.y, point.x), websites)


def is_open_food_place(place: Record) -> bool:
    hierarchy = (place["taxonomy"] or {}).get("hierarchy") or []
    return (
        bool(FOOD.intersection(hierarchy))
        and (place["confidence"] or 0) > MIN_CONFIDENCE
        and "closed" not in (place["operating_status"] or "")
        and bool((place["names"] or {}).get("primary"))
    )


def _city_border(read: ReadOverture) -> Any:
    for area in read("division_area"):
        if area["division_id"] == BORDER and area["class"] == "land":
            border = shapely.from_wkb(area["geometry"])
            shapely.prepare(border)
            return border
    raise OvertureFailed(f"No border for {CITY}: the division ID can change between releases")


def _listing(place: Record, location: Coordinates, corrections: dict[str, str | None]) -> Listing:
    key = place["id"]
    name = place["names"]["primary"]
    address = (place["addresses"] or [None])[0]
    website = own_site(place["websites"] or []) or site_from_emails(name, CITY, place["emails"] or [])
    return Listing(
        id=key,
        name=name,
        city=CITY,
        location=location,
        kinds=tuple(place["taxonomy"]["hierarchy"]),
        address=address and Address(address["freeform"], address["postcode"], address["locality"], address["country"]),
        website=corrections.get(key, website),
        is_corrected=key in corrections,
    )
