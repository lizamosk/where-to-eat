"""Cities, restaurants, and the sources we know them from."""

import time
from collections import Counter
from contextlib import suppress
from typing import Any

from psycopg.errors import ExclusionViolation
from psycopg.types.json import Jsonb

import overture
import states
from db import pool, sql

NEAR = 0.002  # degrees, about 200 meters. The table refuses the same name within 100 meters

City = dict[str, Any]
Restaurant = dict[str, Any]


def cities() -> list[City]:
    return sql("SELECT name, country FROM cities ORDER BY name")


def find_city(text: str) -> City | None:
    """ "malaga" or "Málaga, ES". None also if two countries have it and the text does not say which."""
    name, _, country = (part.strip() for part in text.partition(","))
    rows = sql(
        "SELECT id, name, country FROM cities WHERE lower(unaccent(name)) = lower(unaccent(%s)) "
        "AND %s IN ('', lower(country))",
        name,
        country.lower(),
    )
    return rows[0] if len(rows) == 1 else None


def get(restaurant_id: Any) -> Restaurant:
    return sql("SELECT * FROM restaurants WHERE id = %s", restaurant_id)[0]


def settled(restaurant: Restaurant) -> Restaurant:
    """Waits while somebody else checks it. After a crash of theirs, up to 10 minutes."""
    while restaurant["state"] == "checking":
        states.fail_stuck()
        time.sleep(0.5)
        restaurant = get(restaurant["id"])
    return restaurant


def find(name: str, city_id: Any, location: dict[str, float] | None) -> Restaurant | None:
    """By name: next to this location, or the only one in the city. None if we are not sure."""
    if not location:
        rows = sql(
            "SELECT * FROM restaurants WHERE city_id = %s AND name_key = %s AND lat IS NOT NULL",
            city_id,
            overture.letters(name),
        )
        return rows[0] if len(rows) == 1 else None
    rows = sql(
        "SELECT * FROM restaurants WHERE city_id = %(city)s AND lat BETWEEN %(lat)s - %(near)s AND %(lat)s + %(near)s "
        "AND lng BETWEEN %(lng)s - %(near)s AND %(lng)s + %(near)s ORDER BY abs(lat - %(lat)s) + abs(lng - %(lng)s)",
        city=city_id,
        lat=location["latitude"],
        lng=location["longitude"],
        near=NEAR,
    )
    same = [row for row in rows if overture.is_same(name, row["name"], exact=False)]
    return min(same, key=lambda row: row["name_key"] != overture.letters(name), default=None)


def known_as(source: str, source_id: str) -> Restaurant | None:
    rows = sql(
        "SELECT r.* FROM restaurants r JOIN restaurant_sources s ON s.restaurant_id = r.id "
        "WHERE s.source = %s AND s.source_id = %s",
        source,
        source_id,
    )
    return rows[0] if rows else None


def merge(unlocated: Restaurant, located: Restaurant) -> bool:
    """Makes one restaurant of two: the first has no coordinates, the second has. False if they changed or are busy.

    The one with a menu stays. If both have one, the second."""
    with pool().connection() as conn:  # one transaction
        rows = conn.execute(
            "SELECT *, EXISTS (SELECT 1 FROM menus m WHERE m.restaurant_id = r.id) AS has_menu "
            "FROM restaurants r WHERE id = ANY(%s) ORDER BY id FOR UPDATE",
            [[unlocated["id"], located["id"]]],
        ).fetchall()
        first = next((row for row in rows if row["id"] == unlocated["id"] and row["lat"] is None), None)
        second = next((row for row in rows if row["id"] == located["id"] and row["lat"] is not None), None)
        if not first or not second or "checking" in (first["state"], second["state"]):
            return False
        stays, goes = (second, first) if second["has_menu"] else (first, second)
        conn.execute(
            "UPDATE restaurant_sources SET restaurant_id = %s WHERE restaurant_id = %s", [stays["id"], goes["id"]]
        )
        conn.execute("DELETE FROM restaurants WHERE id = %s", [goes["id"]])
        if stays is first:
            address = second["address"] and Jsonb(second["address"])
            row = conn.execute(
                "UPDATE restaurants SET lat = %s, lng = %s, address = coalesce(%s, address), "
                "website = coalesce(%s, website), updated_at = clock_timestamp() WHERE id = %s RETURNING *",
                [second["lat"], second["lng"], address, second["website"], first["id"]],
            ).fetchone()
            assert row  # locked above
            if row["state"] == "no_website" and row["website"]:
                states.move("restaurants", row, "new", conn)
    return True


def link(google_id: str, name: str, city_id: Any, location: dict[str, float] | None) -> Restaurant | None:
    """Our restaurant for this Google place. Google's name and location only help to find it, we don't save them."""
    known = known_as("google", google_id)
    if known and (known["lat"] is not None or not location):
        return known
    found = find(name, city_id, location) if location else None
    if known:  # we did not know where it is. Now we can see if Overture has it too
        found = found or find(known["name"], city_id, location)
        with suppress(ExclusionViolation):  # a third one with its name is there: leave them as they are
            if found:
                merge(known, found)
        return known_as("google", google_id)
    if found:
        sql(
            "INSERT INTO restaurant_sources (source, source_id, restaurant_id) VALUES ('google', %s, %s) "
            "ON CONFLICT DO NOTHING",
            google_id,
            found["id"],
        )
    return found


def add(google_id: str, name: str, city_id: Any, location: dict[str, float] | None) -> Restaurant:
    """A place that only Google knew. The name is from its own menu, so we may save it. We may not save where it is."""
    found = find(name, city_id, location)
    with pool().connection() as conn:  # one transaction
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [google_id])  # one of two parallel searches
        known = conn.execute(
            "SELECT restaurant_id AS id FROM restaurant_sources WHERE source = 'google' AND source_id = %s", [google_id]
        ).fetchone()
        if not known:
            known = (
                found
                or conn.execute(
                    "INSERT INTO restaurants (city_id, name, state) VALUES (%s, %s, %s) RETURNING id",
                    [city_id, name, states.first(None)],
                ).fetchone()
            )
            assert known  # RETURNING always gives the row here
            conn.execute(
                "INSERT INTO restaurant_sources (source, source_id, restaurant_id) VALUES ('google', %s, %s)",
                [google_id, known["id"]],
            )
    return get(known["id"])


def named(city_id: Any, groups: list[list[str]]) -> list[Restaurant]:
    """Without a menu, and with one word of every group in the name."""
    if not groups:
        return []
    rows = sql(
        "SELECT name, address, lat, lng FROM restaurants r WHERE city_id = %s "
        "AND NOT EXISTS (SELECT 1 FROM menus m WHERE m.restaurant_id = r.id) ORDER BY name",
        city_id,
    )
    return [
        row
        for row in rows
        if all(any(overture.has_word(overture.spaced(row["name"]), word) for word in group) for group in groups)
    ]


def import_overture() -> Counter[str]:
    """Copies the places of the file. Again after a new monthly release: only the changes are saved."""
    counts: Counter[str] = Counter()
    places = overture.read()
    city_ids = {}
    for name in {place["city"] for place in places}:
        city = find_city(name)
        if not city:
            raise ValueError(f"{name} is not in the cities table")
        city_ids[name] = city["id"]
    done = set()
    with pool().connection() as conn:  # one transaction
        known = {
            row["source_id"]: row["restaurant_id"]
            for row in conn.execute("SELECT source_id, restaurant_id FROM restaurant_sources WHERE source = 'overture'")
        }
        for place in places:
            city_id, kind = city_ids[place["city"]], "known"
            restaurant_id = known.get(place["id"])
            if not restaurant_id:
                values = [place["name"], place["address"] and Jsonb(place["address"]), place["lat"], place["lng"]]
                new = conn.execute(
                    "INSERT INTO restaurants (city_id, name, address, lat, lng, website, state) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id",
                    [city_id, *values, place["website"], states.first(place["website"])],
                ).fetchone()
                kind = "new" if new else "merged"
                # Refused as a duplicate: of the closest one with this name
                row = (
                    new
                    or conn.execute(
                        "SELECT id FROM restaurants WHERE city_id = %s AND name_key = %s AND lat IS NOT NULL "
                        "ORDER BY abs(lat - %s) + abs(lng - %s) LIMIT 1",
                        [city_id, overture.letters(place["name"]) or place["name"], place["lat"], place["lng"]],
                    ).fetchone()
                )
                assert row
                restaurant_id = row["id"]
            counts[kind] += 1
            # Of two duplicates always the same one decides
            if (place["website"] or place["corrected"]) and restaurant_id not in done:
                done.add(restaurant_id)
                moved = conn.execute(
                    "UPDATE restaurants SET website = %s, attributes = attributes - 'no_domain_since', "
                    "updated_at = clock_timestamp() "
                    "WHERE id = %s AND website IS DISTINCT FROM %s AND state <> 'checking' RETURNING *",
                    [place["website"], restaurant_id, place["website"]],
                ).fetchone()
                counts["new website"] += bool(moved)
                if moved and place["corrected"]:  # its menus are of another restaurant
                    conn.execute("DELETE FROM menus WHERE restaurant_id = %s", [restaurant_id])
                unchecked = states.first(place["website"])
                if moved and moved["state"] != unchecked and (place["corrected"] or moved["state"] != "ready"):
                    states.move("restaurants", moved, unchecked, conn, checked_at=None)
            conn.execute(
                "INSERT INTO restaurant_sources (source, source_id, restaurant_id) VALUES ('overture', %s, %s) "
                "ON CONFLICT (source, source_id) DO UPDATE SET updated_at = now()",
                [place["id"], restaurant_id],
            )
        # Closed, or we don't want them now. Not those that Google knows too, or that we have checked
        counts["removed"] = conn.execute(
            "DELETE FROM restaurants r WHERE state IN ('new', 'no_website') AND city_id = ANY(%s) "
            "AND EXISTS (SELECT 1 FROM restaurant_sources s WHERE s.restaurant_id = r.id) "
            "AND NOT EXISTS (SELECT 1 FROM restaurant_sources s WHERE s.restaurant_id = r.id "
            "AND (source <> 'overture' OR source_id = ANY(%s)))",
            [list(city_ids.values()), [place["id"] for place in places]],
        ).rowcount
    return counts
