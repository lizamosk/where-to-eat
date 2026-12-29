from collections.abc import Iterator
from contextlib import contextmanager

import psycopg


class Locks:
    def __init__(self, url: str) -> None:
        self._url = url

    @contextmanager
    def hold(self, name: str) -> Iterator[None]:
        """Waits until nobody else, in any process, holds this name. Postgres also frees it if the process dies."""
        # Not from the pool: a lock is held for minutes, and its holder needs the pool. Autocommit: no open transaction
        with psycopg.connect(self._url, autocommit=True) as conn:
            conn.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", [name])
            yield
