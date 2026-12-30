from datetime import datetime

from where_to_eat.adapters.postgres.database import Pool


class Imports:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    def start(self, source: str, now: datetime, next_at: datetime) -> bool:
        """False: it is not time yet. Of several pods, only one can start it."""
        with self._pool.connection() as conn:
            started = conn.execute(
                "INSERT INTO imports (source, next_at) VALUES (%s, %s) "
                "ON CONFLICT (source) DO UPDATE SET next_at = excluded.next_at, updated_at = now() "
                "WHERE imports.next_at <= %s",
                [source, next_at, now],
            )
        return started.rowcount == 1

    def finish(self, source: str, next_at: datetime) -> None:
        with self._pool.connection() as conn:
            conn.execute("UPDATE imports SET next_at = %s, updated_at = now() WHERE source = %s", [next_at, source])

    def next_at(self, source: str) -> datetime:
        with self._pool.connection() as conn:
            [row] = conn.execute("SELECT next_at FROM imports WHERE source = %s", [source])
        next_at: datetime = row[0]
        return next_at
