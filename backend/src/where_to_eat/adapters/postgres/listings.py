from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from psycopg.rows import scalar_row

from where_to_eat.adapters.postgres.database import Pool
from where_to_eat.adapters.postgres.restaurants import Known
from where_to_eat.domain.listing import Listing


class Listings:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    def start_import(self, source: str, now: datetime, next_at: datetime) -> bool:
        """False: it is not time yet. Of several pods, only one can start it."""
        with self._pool.connection() as conn:
            started = conn.execute(
                "INSERT INTO imports (source, next_at) VALUES (%s, %s) "
                "ON CONFLICT (source) DO UPDATE SET next_at = excluded.next_at, updated_at = now() "
                "WHERE imports.next_at <= %s",
                [source, next_at, now],
            )
        return started.rowcount == 1

    def finish_import(self, source: str, next_at: datetime) -> None:
        with self._pool.connection() as conn:
            conn.execute("UPDATE imports SET next_at = %s, updated_at = now() WHERE source = %s", [next_at, source])

    def known(self, source: str) -> dict[str, Known]:
        """By the ID in this source."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT source_id, r.id, website FROM listings JOIN restaurants r ON r.id = restaurant_id "
                "WHERE source = %s",
                [source],
            ).fetchall()
        return {source_id: Known(key, website) for source_id, key, website in rows}

    def restaurants(self) -> set[UUID]:
        with self._pool.connection() as conn:
            return set(conn.cursor(row_factory=scalar_row).execute("SELECT DISTINCT restaurant_id FROM listings"))

    def replace(self, source: str, listings: Mapping[UUID, Sequence[Listing]]) -> None:
        rows = [(source, one.id, key, list(one.kinds)) for key, group in listings.items() for one in group]
        with self._pool.connection() as conn, conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO listings (source, source_id, restaurant_id, kinds) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (source, source_id) DO UPDATE SET kinds = excluded.kinds, updated_at = now() "
                "WHERE listings.kinds IS DISTINCT FROM excluded.kinds",
                rows,
            )
            cursor.execute(
                "DELETE FROM listings WHERE source = %s AND source_id <> ALL(%s)",
                [source, [source_id for _, source_id, *_ in rows]],
            )
