from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from psycopg.rows import class_row
from psycopg.sql import SQL, Composable, Composed, Literal
from psycopg.types.json import Jsonb

from where_to_eat.adapters.postgres.database import Pool
from where_to_eat.domain.dish import Allergen, Diet, Dish, Money
from where_to_eat.domain.geography import Address, City, Coordinates
from where_to_eat.domain.search import DishQuery, FoundDish, Match, Place, PlaceWithDishes, plain

DISH_COLUMNS = SQL("d.menu_id, d.name, d.name_original, d.ingredients, d.price_cents, d.currency, d.allergens, d.diets")


@dataclass(frozen=True, slots=True, kw_only=True)
class DishRow:
    menu_id: UUID
    name: str
    name_original: str
    ingredients: list[str]
    price_cents: int | None
    currency: str | None
    allergens: list[str] | None
    diets: list[str] | None

    def dish(self) -> Dish:
        return Dish(
            name=self.name,
            original_name=self.name_original,
            ingredients=tuple(self.ingredients),
            price=None if self.price_cents is None or self.currency is None else Money(self.price_cents, self.currency),
            allergens=None if self.allergens is None else frozenset(map(Allergen, self.allergens)),
            diets=None if self.diets is None else frozenset(map(Diet, self.diets)),
        )


type DishValues = tuple[UUID, str, str, Jsonb, int | None, str | None, Jsonb | None, Jsonb | None]
INSERT_DISH = (
    "INSERT INTO dishes (menu_id, name, name_original, ingredients, price_cents, currency, allergens, diets) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
)


def dish_values(menu_id: UUID, dish: Dish) -> DishValues:
    return (
        menu_id,
        dish.name,
        dish.original_name,
        Jsonb(dish.ingredients),
        dish.price.cents if dish.price else None,
        dish.price.currency if dish.price else None,
        None if dish.allergens is None else Jsonb(sorted(dish.allergens)),
        None if dish.diets is None else Jsonb(sorted(dish.diets)),
    )


@dataclass(frozen=True, slots=True)
class PlaceRow:
    name: str
    lat: float
    lng: float
    address: dict[str, str | None] | None

    def place(self) -> Place:
        return Place(self.name, Coordinates(self.lat, self.lng), address_of(self.address))


def address_of(parts: dict[str, str | None] | None) -> Address | None:
    if parts is None:
        return None
    return Address(parts.get("street"), parts.get("postcode"), parts.get("city"), parts.get("country"))


@dataclass(frozen=True, slots=True, kw_only=True)
class FoundRow(DishRow):
    restaurant_id: UUID
    url: str
    is_real: bool
    is_exact: bool
    is_alternative: bool
    is_near: bool
    restaurant_name: str
    lat: float
    lng: float
    address: dict[str, str | None] | None

    def place(self) -> Place:
        return Place(self.restaurant_name, Coordinates(self.lat, self.lng), address_of(self.address))

    def match(self) -> Match:
        if self.is_real:
            return Match.EXACT if self.is_exact else Match.SIMILAR
        if self.is_alternative:
            return Match.ALTERNATIVE
        return Match.NEAR if self.is_near else Match.PARTIAL


class DishIndex:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    def places_by_name(self, query: DishQuery, city: City, limit: int) -> list[Place]:
        """Those whose menu we have not read."""
        named = _every(_has(SQL("to_tsvector('food', r.name)"), words) for words in query.restaurant_name_groups)
        with self._pool.connection() as conn, conn.cursor(row_factory=class_row(PlaceRow)) as cursor:
            cursor.execute(
                SQL(
                    "SELECT name, lat, lng, address FROM restaurants r WHERE city_id = {city} AND {named} "
                    "AND NOT EXISTS (SELECT 1 FROM menus m WHERE m.restaurant_id = r.id) ORDER BY name, id LIMIT {limit}"
                ).format(city=city.id, named=named, limit=limit)
            )
            return [row.place() for row in cursor]

    def find_dishes(self, query: DishQuery, city: City) -> list[PlaceWithDishes]:
        rules = _Rules(query)
        with self._pool.connection() as conn:
            rows = (
                conn.cursor(row_factory=class_row(FoundRow))
                .execute(
                    SQL(
                        "SELECT r.id AS restaurant_id, r.name AS restaurant_name, r.lat, r.lng, r.address, m.url, {columns}, "
                        "{real} AS is_real, {exact} AS is_exact, "
                        "{alternative} AS is_alternative, {near} AS is_near "
                        "FROM restaurants r JOIN menus m ON m.restaurant_id = r.id JOIN dishes d ON d.menu_id = m.id "
                        "WHERE r.city_id = {city} AND {wanted} ORDER BY r.id, d.id"
                    ).format(
                        columns=DISH_COLUMNS,
                        real=rules.real,
                        exact=rules.exact,
                        alternative=rules.alternative,
                        near=rules.near,
                        city=city.id,
                        wanted=rules.wanted,
                    )
                )
                .fetchall()
            )
            found: defaultdict[UUID, list[FoundRow]] = defaultdict(list)
            for row in rows:
                found[row.restaurant_id].append(row)
        return [
            PlaceWithDishes(
                key, rows[0].place(), rows[0].url, tuple(FoundDish(row.dish(), row.match()) for row in rows)
            )
            for key, rows in found.items()
        ]


class _Rules:
    """The words of a search as SQL conditions on a dish.

    The kind of dish must be in the name: pancake syrup in a brunch is not a pancake. A diet must be in the name or
    marked on the menu: yogurt with vegan granola is not vegan.
    """

    ANYWHERE = SQL("d.search")
    IN_NAME = SQL("ts_filter(d.search, '{{a}}')").format()  # 'a' is the weight of the name in this column

    def __init__(self, query: DishQuery) -> None:
        main = [_has(field, group) for group in query.main_groups for field in (self.ANYWHERE, self.IN_NAME)]
        self.real = _every([*(_has(self.ANYWHERE, group) for group in query.groups), *main])
        self.exact = _every(_has(self.IN_NAME, group[:1]) for group in query.groups)
        phrases = [phrase.replace("-", " ").split() for phrase in query.similar]
        self.alternative = _any(self._is_dish(words) for words in phrases if words)
        self.near = _has(self.ANYWHERE, query.wider) if query.wider else SQL("FALSE")
        partial = [_every(main)] if main else []
        self.wanted = _every([_any([self.real, self.alternative, *partial]), *map(self._has_diet, query.diets)])

    def _is_dish(self, words: Sequence[str]) -> Composable:
        """All words anywhere, the last one in the name."""
        return SQL("({} @@ plainto_tsquery('food', {}) AND {} @@ plainto_tsquery('food', {}))").format(
            self.ANYWHERE, Literal(" ".join(words)), self.IN_NAME, Literal(words[-1])
        )

    def _has_diet(self, words: Sequence[str]) -> Composable:
        marks = [plain(word) for word in words]
        return SQL("({} OR d.diets ?| {}::text[])").format(_has(self.IN_NAME, words), Literal(marks))


def _has(field: Composable, words: Sequence[str]) -> Composed:
    """One of the words. A word of only stop words like "the" adds nothing."""
    one_of = SQL(" || ").join(
        SQL("phraseto_tsquery('food', {})").format(Literal(word.replace("-", " "))) for word in words
    )
    return SQL("{} @@ ({})").format(field, one_of)


def _every(conditions: Iterable[Composable]) -> Composed:
    return SQL("({})").format(SQL(" AND ").join([SQL("TRUE"), *conditions]))


def _any(conditions: Iterable[Composable]) -> Composed:
    return SQL("({})").format(SQL(" OR ").join([SQL("FALSE"), *conditions]))
