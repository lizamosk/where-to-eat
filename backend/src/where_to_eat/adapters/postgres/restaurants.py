from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from uuid import UUID

from psycopg import Connection
from psycopg.errors import ExclusionViolation
from psycopg.rows import TupleRow, class_row, scalar_row
from psycopg.types.json import Jsonb

from where_to_eat.adapters.postgres.database import Pool
from where_to_eat.adapters.postgres.dishes import DISH_COLUMNS, INSERT_DISH, DishRow, address_of, dish_values
from where_to_eat.domain.branches import Branch
from where_to_eat.domain.dish import Dish
from where_to_eat.domain.geography import City, Coordinates
from where_to_eat.domain.listing import Listing
from where_to_eat.domain.menu import READER_VERSION, Menu
from where_to_eat.domain.names import letters
from where_to_eat.domain.restaurant import (
    Blocked,
    CheckFailed,
    NeverChecked,
    NoMenu,
    Ready,
    Restaurant,
    Status,
    Unreachable,
    WebsiteGone,
)


class CorruptRow(Exception):
    pass


class StaleRestaurant(Exception):
    pass


class DuplicateRestaurant(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Copy:
    menu: Menu
    restaurant_name: str


@dataclass(frozen=True, slots=True)
class Summary:
    id: UUID
    name: str
    website: str | None
    status: Status
    kinds: tuple[str, ...] | None  # None: no source says it
    dish_count: int
    has_old_reading: bool


@dataclass(frozen=True, slots=True)
class Known:
    restaurant_id: UUID
    website: str | None


@dataclass(frozen=True, slots=True)
class StatusColumns:
    state: str
    checked_at: datetime | None = None
    finder_version: int | None = None
    no_domain_since: datetime | None = None

    @classmethod
    def of(cls, status: Status) -> StatusColumns:
        match status:
            case NeverChecked():
                return cls("new")
            case CheckFailed(checked_at):
                return cls("failed", checked_at)
            case Ready(checked_at, version):
                return cls("ready", checked_at, version)
            case NoMenu(checked_at, version):
                return cls("no_menu", checked_at, version)
            case Blocked(checked_at, version):
                return cls("blocked", checked_at, version)
            case Unreachable(checked_at, version, no_domain_since):
                return cls("unreachable", checked_at, version, no_domain_since)
            case WebsiteGone(checked_at, no_domain_since, version):
                return cls("website_gone", checked_at, version, no_domain_since)

    def status(self) -> Status:
        match self:
            case StatusColumns("new", None, None, None):
                return NeverChecked()
            case StatusColumns("failed", datetime() as at, None, None):
                return CheckFailed(at)
            case StatusColumns("ready", datetime() as at, int(version), None):
                return Ready(at, version)
            case StatusColumns("no_menu", datetime() as at, int(version), None):
                return NoMenu(at, version)
            case StatusColumns("blocked", datetime() as at, int(version), None):
                return Blocked(at, version)
            case StatusColumns("unreachable", datetime() as at, int(version), since):
                return Unreachable(at, version, since)
            case StatusColumns("website_gone", datetime() as at, int(version), datetime() as since):
                return WebsiteGone(at, since, version)
            case _:
                raise CorruptRow(f"{self}")


@dataclass(frozen=True, slots=True)
class RestaurantRow:
    id: UUID
    name: str
    address: dict[str, str | None] | None
    lat: float
    lng: float
    website: str | None
    state: str
    checked_at: datetime | None
    finder_version: int | None
    no_domain_since: datetime | None
    revision: int
    city_id: UUID
    city_name: str
    country: str


@dataclass(frozen=True, slots=True)
class MenuRow:
    id: UUID
    url: str
    page_hash: str
    reader_version: int
    language: str | None
    restaurant_name: str

    def menu(self, dishes: Sequence[Dish]) -> Menu:
        return Menu(self.id, self.url, self.page_hash, tuple(dishes), self.reader_version, self.language)


SELECT_MENUS = (
    "SELECT m.id, m.url, m.page_hash, m.reader_version, m.language, r.name AS restaurant_name "
    "FROM menus m JOIN restaurants r ON r.id = m.restaurant_id "
)


class Restaurants:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    def get(self, restaurant_id: UUID) -> Restaurant:
        with self._pool.connection() as conn:
            row = (
                conn.cursor(row_factory=class_row(RestaurantRow))
                .execute(
                    "SELECT r.id, r.name, address, lat, lng, website, state, checked_at, finder_version, "
                    "no_domain_since, revision, city_id, c.name AS city_name, country "
                    "FROM restaurants r JOIN cities c ON c.id = city_id WHERE r.id = %s",
                    [restaurant_id],
                )
                .fetchone()
            )
            if not row:
                raise LookupError(f"no restaurant {restaurant_id}")
            menus = (
                conn.cursor(row_factory=class_row(MenuRow))
                .execute(SELECT_MENUS + "WHERE restaurant_id = %s ORDER BY m.id", [restaurant_id])
                .fetchall()
            )
            dishes = _dishes(conn, [menu.id for menu in menus])
            pages = conn.cursor(row_factory=scalar_row).execute(
                "SELECT page_hash FROM pages_without_menu WHERE restaurant_id = %s AND reader_version = %s",
                [restaurant_id, READER_VERSION],
            )
            columns = StatusColumns(row.state, row.checked_at, row.finder_version, row.no_domain_since)
            return Restaurant(
                id=row.id,
                name=row.name,
                city=City(row.city_id, row.city_name, row.country),
                location=Coordinates(row.lat, row.lng),
                address=address_of(row.address),
                website=row.website,
                status=columns.status(),
                menus=tuple(menu.menu(dishes[menu.id]) for menu in menus),
                pages_without_menu=frozenset(pages),
                revision=row.revision,
            )

    def add(self, restaurant: Restaurant) -> None:
        try:
            with self._pool.connection() as conn:
                conn.execute(
                    "INSERT INTO restaurants (id, city_id, name, address, lat, lng, website) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    [
                        restaurant.id,
                        restaurant.city.id,
                        restaurant.name,
                        restaurant.address and Jsonb(asdict(restaurant.address)),
                        restaurant.location.latitude,
                        restaurant.location.longitude,
                        restaurant.website,
                    ],
                )
        except ExclusionViolation as error:
            raise DuplicateRestaurant(restaurant.name) from error

    def save(self, restaurant: Restaurant) -> Restaurant:
        status = StatusColumns.of(restaurant.status)
        try:
            with self._pool.connection() as conn:
                saved = conn.execute(
                    "UPDATE restaurants SET name = %s, website = %s, state = %s, checked_at = %s, finder_version = %s, "
                    "no_domain_since = %s, revision = revision + 1, updated_at = now() WHERE id = %s AND revision = %s",
                    [
                        restaurant.name,
                        restaurant.website,
                        status.state,
                        status.checked_at,
                        status.finder_version,
                        status.no_domain_since,
                        restaurant.id,
                        restaurant.revision,
                    ],
                )
                if not saved.rowcount:
                    raise StaleRestaurant(restaurant.name)
                _save_menus(conn, restaurant)
                _save_pages_without_menu(conn, restaurant)
        except ExclusionViolation as error:
            raise DuplicateRestaurant(restaurant.name) from error
        return replace(restaurant, revision=restaurant.revision + 1)

    def branch(self, restaurant: Restaurant) -> Branch:
        with self._pool.connection() as conn:
            text = conn.cursor(row_factory=scalar_row)
            cities = text.execute("SELECT name FROM cities WHERE country = %s", [restaurant.city.country]).fetchall()
            streets = text.execute(
                "SELECT DISTINCT address->>'street' FROM restaurants "
                "WHERE city_id = %s AND address->>'street' IS NOT NULL",
                [restaurant.city.id],
            ).fetchall()
        street = restaurant.address.street if restaurant.address else None
        return Branch(restaurant.name, restaurant.city.name, street, tuple(cities), tuple(streets))

    def find_copy(self, page_hash: str, url: str, *, not_of: UUID, read_after: datetime) -> Copy | None:
        """The same menu, or of the same address if it was read lately: some pages change on every load."""
        with self._pool.connection() as conn:
            row = (
                conn.cursor(row_factory=class_row(MenuRow))
                .execute(
                    SELECT_MENUS + "WHERE m.reader_version = %(version)s AND (page_hash = %(hash)s "
                    "OR url = %(url)s AND r.id <> %(own)s AND m.created_at > %(after)s) "
                    "ORDER BY page_hash = %(hash)s DESC, m.created_at DESC LIMIT 1",
                    {"version": READER_VERSION, "hash": page_hash, "url": url, "own": not_of, "after": read_after},
                )
                .fetchone()
            )
            if not row:
                return None
            return Copy(row.menu(_dishes(conn, [row.id])[row.id]), row.restaurant_name)

    def is_page_without_menu(self, page_hash: str, city: City) -> bool:
        """Only in the same city: a menu in foreign money is one too, and that depends on the country."""
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT 1 FROM pages_without_menu JOIN restaurants r ON r.id = restaurant_id "
                "WHERE page_hash = %s AND reader_version = %s AND city_id = %s LIMIT 1",
                [page_hash, READER_VERSION, city.id],
            ).fetchone()
        return row is not None

    def summaries(self, city: City | None) -> list[Summary]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT id, name, website, state, checked_at, finder_version, no_domain_since, "
                "(SELECT kinds FROM listings l WHERE l.restaurant_id = r.id AND kinds IS NOT NULL "
                "ORDER BY source, source_id LIMIT 1), "
                "(SELECT count(*) FROM menus m JOIN dishes d ON d.menu_id = m.id WHERE m.restaurant_id = r.id), "
                "EXISTS (SELECT 1 FROM menus m WHERE m.restaurant_id = r.id AND reader_version <> %(version)s) "
                "FROM restaurants r WHERE %(city)s::uuid IS NULL OR city_id = %(city)s",
                {"version": READER_VERSION, "city": city and city.id},
            ).fetchall()
        return [
            Summary(
                key,
                name,
                website,
                StatusColumns(*status).status(),
                None if kinds is None else tuple(kinds),
                dish_count,
                has_old_reading,
            )
            for key, name, website, *status, kinds, dish_count, has_old_reading in rows
        ]

    def known_listings(self, source: str) -> dict[str, Known]:
        """By the ID in this source."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT source_id, r.id, website FROM listings JOIN restaurants r ON r.id = restaurant_id "
                "WHERE source = %s",
                [source],
            ).fetchall()
        return {source_id: Known(key, website) for source_id, key, website in rows}

    def closest_with_name(self, name: str, city: City, location: Coordinates) -> Known:
        with self._pool.connection() as conn:
            row = (
                conn.cursor(row_factory=class_row(Known))
                .execute(
                    "SELECT id AS restaurant_id, website FROM restaurants WHERE city_id = %s AND name_key = %s "
                    "ORDER BY abs(lat - %s) + abs(lng - %s) LIMIT 1",
                    [city.id, letters(name) or name, location.latitude, location.longitude],
                )
                .fetchone()
            )
        if not row:
            raise LookupError(f"no restaurant {name} in {city.name}")
        return row

    def save_listings(self, source: str, listings: Mapping[UUID, Sequence[Listing]]) -> None:
        rows = [(source, one.id, key, list(one.kinds)) for key, group in listings.items() for one in group]
        with self._pool.connection() as conn, conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO listings (source, source_id, restaurant_id, kinds) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (source, source_id) DO UPDATE SET kinds = excluded.kinds, updated_at = now() "
                "WHERE listings.kinds IS DISTINCT FROM excluded.kinds",
                rows,
            )

    def remove_unlisted(self, source: str, cities: Sequence[City], *, listed: Sequence[str]) -> int:
        """Those that nobody checked, and that are in no source any more. `listed`: all IDs that this source has now."""
        with self._pool.connection() as conn:
            rows = conn.cursor(row_factory=scalar_row).execute(
                "SELECT id FROM restaurants r WHERE state = 'new' AND city_id = ANY(%s) "
                "AND NOT EXISTS (SELECT 1 FROM menus m WHERE m.restaurant_id = r.id) FOR UPDATE",
                [[city.id for city in cities]],
            )
            unchecked = list(rows)
            conn.execute(
                "DELETE FROM listings WHERE restaurant_id = ANY(%s) AND source = %s AND source_id <> ALL(%s)",
                [unchecked, source, list(listed)],
            )
            return conn.execute(
                "DELETE FROM restaurants r WHERE id = ANY(%s) "
                "AND NOT EXISTS (SELECT 1 FROM listings l WHERE l.restaurant_id = r.id)",
                [unchecked],
            ).rowcount


def _dishes(conn: Connection[TupleRow], menu_ids: Sequence[UUID]) -> defaultdict[UUID, list[Dish]]:
    result: defaultdict[UUID, list[Dish]] = defaultdict(list)
    rows = conn.cursor(row_factory=class_row(DishRow)).execute(
        b"SELECT " + DISH_COLUMNS.as_bytes(conn) + b" FROM dishes d WHERE menu_id = ANY(%s) ORDER BY d.id",
        [list(menu_ids)],
    )
    for row in rows:
        result[row.menu_id].append(row.dish())
    return result


def _save_menus(conn: Connection[TupleRow], restaurant: Restaurant) -> None:
    """A menu never changes: another reading is another menu. Only its address can."""
    ids = [menu.id for menu in restaurant.menus]
    conn.execute("DELETE FROM menus WHERE restaurant_id = %s AND id <> ALL(%s)", [restaurant.id, ids])
    rows = conn.cursor(row_factory=scalar_row).execute("SELECT id FROM menus WHERE id = ANY(%s)", [ids])
    saved = set(rows)
    for menu in restaurant.menus:
        if menu.id in saved:
            conn.execute(
                "UPDATE menus SET url = %s, updated_at = now() WHERE id = %s AND url <> %s",
                [menu.url, menu.id, menu.url],
            )
            continue
        conn.execute(
            "INSERT INTO menus (id, restaurant_id, url, page_hash, reader_version, language) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            [menu.id, restaurant.id, menu.url, menu.page_hash, menu.reader_version, menu.language],
        )
        conn.cursor().executemany(INSERT_DISH, [dish_values(menu.id, dish) for dish in menu.dishes])


def _save_pages_without_menu(conn: Connection[TupleRow], restaurant: Restaurant) -> None:
    pages = list(restaurant.pages_without_menu)
    conn.execute(
        "DELETE FROM pages_without_menu WHERE restaurant_id = %s",
        [restaurant.id],
    )
    conn.execute(
        "INSERT INTO pages_without_menu SELECT %s, page, %s FROM unnest(%s::text[]) AS page",
        [restaurant.id, READER_VERSION, pages],
    )
