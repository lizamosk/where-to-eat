import atexit
import csv
import os
import threading
from pathlib import Path
from typing import Any

from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

SCHEMA = Path(__file__).with_name("schema.sql")
CITIES = Path(__file__).with_name("cities.csv")
MOVE = Path(__file__).with_name("move_data.sql")

connections: ConnectionPool[Connection[DictRow]] | None = None
lock = threading.Lock()


class LimitReached(Exception):
    """The free Google requests of this month, or the AI limit at OpenRouter, are used."""


def pool() -> ConnectionPool[Connection[DictRow]]:
    """Opened on the first query. A `with pool().connection()` block is one transaction."""
    global connections
    with lock:
        if connections is None:
            connections = ConnectionPool(
                os.environ.get("DATABASE_URL", "postgresql:///where_to_eat"),
                kwargs={"row_factory": dict_row},
                min_size=1,
                max_size=4,
                check=ConnectionPool.check_connection,  # Postgres restarted
                open=True,
            )
            atexit.register(connections.close)  # or Python can't stop the pool's threads
    return connections


def sql(query: str, *args: Any, **named: Any) -> list[dict[str, Any]]:
    """Run one query. Values go to %s, or to %(name)s, never into the text."""
    with pool().connection() as conn:
        cursor = conn.execute(query, named or args or None)
        return cursor.fetchall() if cursor.description else []


def create_tables() -> None:
    """Only for an empty database."""
    with pool().connection() as conn:  # one transaction
        add_tables(conn)


def add_tables(conn: Connection[DictRow]) -> None:
    conn.execute(SCHEMA.read_text())
    with CITIES.open(encoding="utf-8", newline="") as file:
        conn.cursor().executemany(
            "INSERT INTO cities (geoname_id, country, name) VALUES (%(geoname_id)s, %(country)s, %(name)s)",
            list(csv.DictReader(file)),
        )


def move_data() -> None:
    """Once: from the tables of December 2026 to the new ones. The old ones stay in the schema "old"."""
    with pool().connection() as conn:  # one transaction: an error changes nothing
        conn.execute("ALTER SCHEMA public RENAME TO old")
        conn.execute("CREATE SCHEMA public")
        conn.execute("ALTER EXTENSION unaccent SET SCHEMA public")
        add_tables(conn)
        conn.execute(MOVE.read_text())
