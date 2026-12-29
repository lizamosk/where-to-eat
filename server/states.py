"""All states, and the only code that changes them."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, LiteralString

from psycopg import Connection, sql
from psycopg.rows import DictRow

from db import pool

Row = dict[str, Any]

# new: never checked, has a website. no_website: never checked, we know no website for it.
# ready: has a menu. unreachable: its website does not work now. website_gone: the domain does not exist any more,
# the restaurant itself can still be open. failed: our own error
RESULTS = {"ready", "no_menu", "blocked", "unreachable", "website_gone", "failed"}
# table: {state: the next states}
MOVES: dict[LiteralString, dict[str, set[str]]] = {
    "restaurants": {
        "new": {"checking", "no_website"},
        "no_website": {"checking", "new"},  # a search can check it: Google may know a website
        "checking": RESULTS,
        # new, no_website: we got another website for it, or lost it
        **{result: {"checking", "new", "no_website"} for result in RESULTS},
    },
    "searches": {"searching": {"done", "failed"}},
}
SEARCH_SECONDS = 300.0  # then the user gets what we have
STOPPED = "The search stopped. Please search again."
NOW = sql.SQL("clock_timestamp()")


class InvalidMove(Exception):
    """A bug: this state can't follow the old one."""


def first(website: str | None) -> str:
    """The state of a restaurant that we never checked."""
    return "new" if website else "no_website"


@contextmanager
def use(conn: Connection[DictRow] | None) -> Iterator[Connection[DictRow]]:
    """The caller's transaction, or a new one."""
    if conn:
        yield conn
    else:
        with pool().connection() as new:
            yield new


def change(table: LiteralString, new: str, columns: Row) -> sql.Composed:
    """UPDATE ... SET. A value can be SQL, like NOW."""
    values: Row = {"state": new, **columns, "updated_at": NOW}
    pairs = [sql.SQL("{} = {}").format(sql.Identifier(name), value) for name, value in values.items()]
    return sql.SQL("UPDATE {} SET {} ").format(sql.Identifier(table), sql.SQL(", ").join(pairs))


def move(
    table: LiteralString, row: Row, new: str, conn: Connection[DictRow] | None = None, **columns: Any
) -> Row | None:
    """The row in its new state. None if it changed after we read it: this call is late, or is made twice."""
    old = row["state"]
    if new not in MOVES[table].get(old, ()):
        raise InvalidMove(f"{table}: {old} -> {new}")
    same = sql.SQL("WHERE id = {} AND state = {} AND updated_at = {} RETURNING *").format(
        row["id"], old, row["updated_at"]
    )
    with use(conn) as conn:
        return conn.execute(change(table, new, columns) + same).fetchone()


def move_all(table: LiteralString, new: str, condition: LiteralString, *values: Any, **columns: Any) -> int:
    """Every row with this condition whose state allows the move. Returns how many."""
    before = [old for old, allowed in MOVES[table].items() if new in allowed]
    where = sql.SQL("WHERE state = ANY({}) AND ").format(before)
    with pool().connection() as conn:
        return conn.execute(change(table, new, columns) + where + sql.SQL(condition).format(*values)).rowcount


def fail_stuck() -> None:
    """After a crash or a restart nobody finishes these rows."""
    move_all("restaurants", "failed", "checked_at < now() - interval '10 minutes'")
    old = f"{SEARCH_SECONDS + 60} seconds"  # longer than a search can run
    move_all("searches", "failed", "created_at < now() - {}::interval", old, error=STOPPED, expires_at=NOW)
