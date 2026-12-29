import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime

from where_to_eat.adapters.postgres.history import History
from where_to_eat.domain.history import KEEP_SEARCHES_FOR, error_name

log = logging.getLogger(__name__)


class RunJob:
    def __init__(self, history: History, clock: Callable[[], datetime]) -> None:
        self._history = history
        self._clock = clock

    @contextmanager
    def __call__(self, job: str) -> Iterator[dict[str, object]]:
        """Saves the facts that the job puts in, and how it ended. A run that was killed leaves nothing."""
        started_at = self._clock()
        facts: dict[str, object] = {}
        try:
            yield facts
        except BaseException as error:
            facts["error"] = error_name(error)
            raise
        finally:
            self._save(job, facts, started_at)
            self._forget_old_searches(started_at)

    def _save(self, job: str, facts: dict[str, object], started_at: datetime) -> None:
        try:
            self._history.add_job_run(job, facts, started_at, self._clock())
        except Exception:  # the job did its work, or has its own error
            log.exception("Could not save the run of the job")

    def _forget_old_searches(self, now: datetime) -> None:
        try:
            self._history.forget_searches(before=now - KEEP_SEARCHES_FOR)
        except Exception:  # the same, and the next run tries again
            log.exception("Could not forget old searches")
