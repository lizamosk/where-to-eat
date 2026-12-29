from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime

from where_to_eat.adapters.postgres.history import History
from where_to_eat.domain.history import KEEP_SEARCHES_FOR, error_name


class RunJob:
    def __init__(self, history: History, clock: Callable[[], datetime]) -> None:
        self._history = history
        self._clock = clock

    @contextmanager
    def __call__(self, job: str) -> Iterator[dict[str, object]]:
        """The job puts its facts in the dict. A run that was killed is not saved."""
        started_at = self._clock()
        facts: dict[str, object] = {}
        try:
            yield facts
        except BaseException as error:
            facts["error"] = error_name(error)
            raise
        finally:
            self._history.add_job_run(job, facts, started_at, self._clock())
            self._history.forget_searches(before=started_at - KEEP_SEARCHES_FOR)
