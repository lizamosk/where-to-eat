from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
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
from where_to_eat.domain.menu import READER_VERSION, Menu
from where_to_eat.domain.menu_check import MenuFound
from where_to_eat.domain.names import letters
from where_to_eat.domain.restaurant import (
    Check,
    Failed,
    Found,
    Reason,
    Restaurant,
    Running,
    State,
    Summary,
)


class CorruptRow(Exception):
    pass


class StaleRestaurant(Exception):
    """Somebody else has started or ended a check of it, or changed its website."""


class DuplicateRestaurant(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Known:
    restaurant_id: UUID
    website: str | None


@dataclass(frozen=True, slots=True)
class CheckRow:
    state: str
    reason: str | None
    started_at: datetime
    attributes: Mapping[str, object]

    @classmethod
    def of(cls, check: Check) -> CheckRow:
        match check:
            case Running(started_at, times_down):
                return cls("running", None, started_at, {"times_down": times_down})
            case Found(started_at, version):
                return cls("found", None, started_at, {"finder_version": version})
            case Failed(started_at, reason, times_down, version, error):
                details = {"finder_version": version, "times_down": times_down, "error": error}
                return cls("failed", reason.value, started_at, details)

    def check(self) -> Check:
        match self:
            case CheckRow("running", None, at, {"times_down": int(times_down)}):
                return Running(at, times_down)
            case CheckRow("found", None, at, {"finder_version": int(version)}):
                return Found(at, version)
            case CheckRow(
                "failed",
                str(reason),
                at,
                {"finder_version": int(version), "times_down": int(times_down), "error": str() | None as error},
            ):
                return Failed(at, Reason(reason), times_down, version, error)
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
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")  # a check can end between these queries
            row = (
                conn.cursor(row_factory=class_row(RestaurantRow))
                .execute(
                    "SELECT r.id, r.name, address, lat, lng, website, city_id, c.name AS city_name, country "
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
            return Restaurant(
                id=row.id,
                name=row.name,
                city=City(row.city_id, row.city_name, row.country),
                location=Coordinates(row.lat, row.lng),
                address=address_of(row.address),
                website=row.website,
                last_check=_last_check(conn, row.id),
                menus=tuple(menu.menu(dishes[menu.id]) for menu in menus),
                pages_without_menu=frozenset(pages),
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

    def save_state(self, restaurant_id: UUID, state: State) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "UPDATE restaurants SET state = %s, updated_at = now() WHERE id = %s", [state.value, restaurant_id]
            )

    def save_check(self, restaurant_id: UUID, seen: Check | None, check: Check) -> None:
        """Of all who have seen the same last check, in any process, only one succeeds. The others: StaleRestaurant."""
        with self._pool.connection() as conn:
            _save_check(conn, restaurant_id, seen, check)

    def save(self, restaurant: Restaurant, seen: Check | None) -> None:
        """`seen`: the last check that it had before our change."""
        try:
            with self._pool.connection() as conn:
                _save_check(conn, restaurant.id, seen, restaurant.last_check)
                conn.execute(
                    "UPDATE restaurants SET name = %s, website = %s, updated_at = now() WHERE id = %s",
                    [restaurant.name, restaurant.website, restaurant.id],
                )
                _save_menus(conn, restaurant)
                _save_pages_without_menu(conn, restaurant)
        except ExclusionViolation as error:
            raise DuplicateRestaurant(restaurant.name) from error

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

    def find_copy(self, page_hash: str, url: str, *, not_of: UUID, read_after: datetime) -> MenuFound | None:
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
            return MenuFound(row.menu(_dishes(conn, [row.id])[row.id]), row.restaurant_name)

    def is_page_without_menu(self, page_hash: str, city: City) -> bool:
        """Only in the same city: a menu in foreign money is one too, and that depends on the country."""
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT 1 FROM pages_without_menu JOIN restaurants r ON r.id = restaurant_id "
                "WHERE page_hash = %s AND reader_version = %s AND city_id = %s LIMIT 1",
                [page_hash, READER_VERSION, city.id],
            ).fetchone()
        return row is not None

    def summaries(self) -> list[Summary]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT r.id, name, website, r.state, c.state, c.reason, c.started_at, c.attributes, "
                "(SELECT count(*) FROM menus m JOIN dishes d ON d.menu_id = m.id WHERE m.restaurant_id = r.id), "
                "EXISTS (SELECT 1 FROM menus m WHERE m.restaurant_id = r.id AND reader_version <> %s) "
                "FROM restaurants r LEFT JOIN menu_checks c ON c.restaurant_id = r.id",
                [READER_VERSION],
            ).fetchall()
        return [
            Summary(
                key,
                name,
                website,
                State(state),
                None if check[0] is None else CheckRow(*check).check(),
                dish_count,
                has_old_reading,
            )
            for key, name, website, state, *check, dish_count, has_old_reading in rows
        ]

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


def _dishes(conn: Connection[TupleRow], menu_ids: Sequence[UUID]) -> defaultdict[UUID, list[Dish]]:
    result: defaultdict[UUID, list[Dish]] = defaultdict(list)
    rows = conn.cursor(row_factory=class_row(DishRow)).execute(
        b"SELECT " + DISH_COLUMNS.as_bytes(conn) + b" FROM dishes d WHERE menu_id = ANY(%s) ORDER BY d.id",
        [list(menu_ids)],
    )
    for row in rows:
        result[row.menu_id].append(row.dish())
    return result


def _last_check(conn: Connection[TupleRow], restaurant_id: UUID) -> Check | None:
    row = (
        conn.cursor(row_factory=class_row(CheckRow))
        .execute(
            "SELECT state, reason, started_at, attributes FROM menu_checks WHERE restaurant_id = %s", [restaurant_id]
        )
        .fetchone()
    )
    return row.check() if row else None


def _save_check(conn: Connection[TupleRow], restaurant_id: UUID, seen: Check | None, check: Check | None) -> None:
    # Locked, because a check that is not there yet can't be compared in one statement
    conn.execute("SELECT 1 FROM restaurants WHERE id = %s FOR UPDATE", [restaurant_id])
    if _last_check(conn, restaurant_id) != seen:
        raise StaleRestaurant(f"{restaurant_id} has another last check")
    if check is None:
        conn.execute("DELETE FROM menu_checks WHERE restaurant_id = %s", [restaurant_id])
        return
    row = CheckRow.of(check)
    conn.execute(
        "INSERT INTO menu_checks (restaurant_id, state, reason, started_at, attributes) VALUES (%s, %s, %s, %s, %s) "
        "ON CONFLICT (restaurant_id) DO UPDATE SET state = excluded.state, reason = excluded.reason, "
        "started_at = excluded.started_at, attributes = excluded.attributes, updated_at = now()",
        [restaurant_id, row.state, row.reason, row.started_at, Jsonb(row.attributes)],
    )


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
