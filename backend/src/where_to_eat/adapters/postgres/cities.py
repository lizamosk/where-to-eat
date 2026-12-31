from psycopg.rows import class_row

from where_to_eat.adapters.postgres.database import Pool
from where_to_eat.domain.geography import City


class Cities:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    def active(self) -> list[City]:
        with self._pool.connection() as conn:
            cursor = conn.cursor(row_factory=class_row(City))
            return cursor.execute(
                "SELECT id, name, country FROM cities WHERE state = 'active' ORDER BY name"
            ).fetchall()

    def update_states(self) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "UPDATE cities c SET state = new.state, updated_at = now() FROM (SELECT id, CASE WHEN EXISTS "
                "(SELECT 1 FROM restaurants r WHERE r.city_id = cities.id AND r.state <> 'deleted') "
                "THEN 'active' ELSE 'inactive' END AS state FROM cities) new "
                "WHERE new.id = c.id AND new.state <> c.state"
            )

    def find(self, text: str) -> City | None:
        """ "malaga" or "Málaga, ES". None also if two countries have it and the text does not say which."""
        name, _, country = (part.strip() for part in text.partition(","))
        with self._pool.connection() as conn:
            rows = (
                conn.cursor(row_factory=class_row(City))
                .execute(
                    "SELECT id, name, country FROM cities WHERE lower(unaccent(name)) = lower(unaccent(%s)) "
                    "AND %s IN ('', lower(country))",
                    [" ".join(name.split()), country.lower()],
                )
                .fetchall()
            )
        return rows[0] if len(rows) == 1 else None
