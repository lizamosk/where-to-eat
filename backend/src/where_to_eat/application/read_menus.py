import logging
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from threading import Event

from where_to_eat.adapters.ai import AiLimitReached
from where_to_eat.adapters.postgres.restaurants import Restaurants, StaleRestaurant
from where_to_eat.application.check_menus import Checked, CheckMenus
from where_to_eat.domain.history import error_name
from where_to_eat.domain.menu_check import Outcome
from where_to_eat.domain.restaurant import (
    Checking,
    Deleted,
    Failed,
    New,
    Ready,
    Reason,
    Summary,
)

log = logging.getLogger(__name__)
NOT_READ = "not read"


@dataclass(frozen=True, slots=True)
class Totals:
    by_result: Counter[str]
    by_error: Counter[str]

    @property
    def has_progress(self) -> bool:
        """False: something is wrong with the AI, the internet or us."""
        return not self.by_result.keys() <= {"failed", "unreachable", NOT_READ}


class ReadMenus:
    def __init__(
        self,
        restaurants: Restaurants,
        check: CheckMenus,
        clock: Callable[[], datetime],
        workers: int,
    ) -> None:
        self._restaurants = restaurants
        self._check = check
        self._clock = clock
        self._workers = workers

    def due(self) -> list[Summary]:
        now = self._clock()
        due = [one for one in self._restaurants.summaries() if one.is_due(now)]
        return sorted(due, key=lambda one: (one.waiting_since, one.id))

    def __call__(self, due: Sequence[Summary], report: Callable[[str], None], stop: Event) -> Totals:
        """`stop`: finish what has started, and start no more."""
        limit_used = Event()
        failures: list[str] = []

        def read(summary: Summary) -> str:
            if limit_used.is_set() or stop.is_set():
                return NOT_READ
            try:
                result, line = _describe(self._check(summary.id, summary.status))
            except StaleRestaurant:
                result, line = NOT_READ, "another check or an import was faster"
            except Exception as error:  # whatever it is, the other restaurants go on
                if isinstance(error, AiLimitReached):  # the others would fail too
                    limit_used.set()
                log.debug("%s", summary.name, exc_info=True)
                result, line = "failed", f"error: {str(error) or type(error).__name__}"
                failures.append(error_name(error))
            report(f"{summary.name}: {line}")
            return result

        with ThreadPoolExecutor(self._workers, "restaurant") as pool:
            results = Counter(pool.map(read, due))
        return Totals(results, Counter(failures))


def _describe(checked: Checked) -> tuple[str, str]:
    match checked.restaurant.status:
        case Ready() if checked.outcome is Outcome.NOTHING_READ:
            return "failed", "can't read the menu, the old dishes stay"
        case Ready():
            return checked.outcome.name.lower(), f"{checked.restaurant.dish_count} dishes"
        case Failed(reason=Reason.NO_MENU):
            return "without a menu", "no menu"
        case Failed(reason=Reason.BLOCKED):
            return "blocked", "robots.txt does not allow us"
        case Failed(reason=Reason.UNREACHABLE):
            return "unreachable", "the website is down"
        case Failed(reason=Reason.WEBSITE_GONE):
            return "gone", "the website does not exist any more"
        case New() | Checking() | Failed() | Deleted():
            raise AssertionError(f"a check can't end as {checked.restaurant.status}")
