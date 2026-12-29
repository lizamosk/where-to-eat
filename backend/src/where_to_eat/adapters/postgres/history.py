import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime

from psycopg.types.json import Jsonb

from where_to_eat.adapters.postgres.database import Pool
from where_to_eat.domain.history import milliseconds

log = logging.getLogger(__name__)


@contextmanager
def _logged(failure: str) -> Iterator[None]:
    try:
        yield
    except Exception:
        log.exception(failure)


class History:
    """The searches and the runs of the jobs. A failure is only logged: the search or job matters more than its record."""

    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    def add_search(
        self,
        city: str,
        dish: str,
        result: str,
        attributes: Mapping[str, object],
        started_at: datetime,
        ended_at: datetime,
    ) -> None:
        # the user waits, so not the usual 30 seconds for a connection
        with _logged("Could not save the search"), self._pool.connection(timeout=2) as conn:
            conn.execute(
                "INSERT INTO searches (searched_at, city, dish, result, total_ms, attributes) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                [
                    started_at,
                    city,
                    dish,
                    result,
                    milliseconds(started_at, ended_at),
                    Jsonb(attributes),
                ],
            )

    def add_job_run(self, job: str, attributes: Mapping[str, object], started_at: datetime, ended_at: datetime) -> None:
        with _logged("Could not save the run of the job"), self._pool.connection() as conn:
            conn.execute(
                "INSERT INTO job_runs (job, started_at, total_ms, attributes) VALUES (%s, %s, %s, %s)",
                [job, started_at, milliseconds(started_at, ended_at), Jsonb(attributes)],
            )

    def forget_searches(self, before: datetime) -> None:
        with _logged("Could not forget old searches"), self._pool.connection() as conn:
            conn.execute("DELETE FROM searches WHERE searched_at < %s", [before])
