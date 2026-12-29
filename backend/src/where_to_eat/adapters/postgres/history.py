from collections.abc import Mapping
from datetime import datetime

from psycopg.types.json import Jsonb

from where_to_eat.adapters.postgres.database import Pool
from where_to_eat.domain.history import milliseconds


class History:
    """What happened: the searches and the runs of the jobs."""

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
        with self._pool.connection(timeout=2) as conn:  # the user waits, not the usual 30 seconds
            conn.execute(
                "INSERT INTO searches (searched_at, city, dish, result, total_ms, attributes) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                [
                    started_at,
                    city.replace("\0", ""),  # Postgres can't hold it
                    dish.replace("\0", ""),
                    result,
                    milliseconds(started_at, ended_at),
                    Jsonb(attributes),
                ],
            )

    def add_job_run(self, job: str, attributes: Mapping[str, object], started_at: datetime, ended_at: datetime) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "INSERT INTO job_runs (job, started_at, total_ms, attributes) VALUES (%s, %s, %s, %s)",
                [job, started_at, milliseconds(started_at, ended_at), Jsonb(attributes)],
            )

    def forget_searches(self, before: datetime) -> None:
        with self._pool.connection() as conn:
            conn.execute("DELETE FROM searches WHERE searched_at < %s", [before])
