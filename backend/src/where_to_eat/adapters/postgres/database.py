import logging
import os
from collections import Counter
from pathlib import Path

from psycopg import Connection
from psycopg.rows import TupleRow
from psycopg_pool import ConnectionPool
from yoyo import exceptions, get_backend, read_migrations

from where_to_eat.adapters.postgres.locks import Locks

log = logging.getLogger(__name__)

type Pool = ConnectionPool[Connection[TupleRow]]


def open_pool(url: str) -> Pool:
    """Fails now if the database does not answer. A `with pool.connection()` block is one transaction."""
    pool = ConnectionPool(url, min_size=1, max_size=10, check=ConnectionPool.check_connection, open=True)
    pool.wait(timeout=30)
    return pool


def migrate(url: str, folder: Path = Path("migrations")) -> int:
    """Several copies can start at once: the first one migrates, the others wait."""
    if not folder.is_dir():
        raise FileNotFoundError(f"No migrations in {folder}{os.sep}")
    migrations = read_migrations(str(folder))
    numbers = Counter(migration.id.partition(".")[0] for migration in migrations)
    if repeated := [number for number, count in numbers.items() if count > 1]:
        raise exceptions.MigrationConflict(f"Several migrations have the number {', '.join(repeated)}")
    # Not the lock of yoyo: it stays in the database if the process dies, and then nothing starts any more
    with (
        Locks(url).hold("migrations"),
        get_backend(url.replace("postgresql://", "postgresql+psycopg://", 1)) as backend,
    ):
        waiting = backend.to_apply(migrations)
        if waiting:
            log.info(f"Migrating the database: {', '.join(one.id for one in waiting)}")
        backend.apply_migrations(waiting)
    return len(waiting)
