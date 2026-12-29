import logging
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from threading import Event

from where_to_eat.adapters.ai import AiLimitReached
from where_to_eat.adapters.postgres.restaurants import Restaurants
from where_to_eat.application.check_menus import Checked, CheckMenus
from where_to_eat.domain.geography import City
from where_to_eat.domain.history import error_name
from where_to_eat.domain.menu_check import Outcome
from where_to_eat.domain.restaurant import (
    Blocked,
    CheckFailed,
    NeverChecked,
    NoMenu,
    Ready,
    Summary,
    Unreachable,
    WebsiteGone,
)

log = logging.getLogger(__name__)
NOT_READ = "not read"


@dataclass(frozen=True, slots=True)
class Totals:
    results: Counter[str]  # restaurants by how they ended
    errors: Counter[str]  # failed ones by the name of the error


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

    def __call__(self, report: Callable[[str], None], city: City | None = None, limit: int | None = None) -> Totals:
        limit_used = Event()
        failures: list[str] = []

        def read(summary: Summary) -> str:
            if limit_used.is_set():
                return NOT_READ
            try:
                result, line = _describe(self._check(summary.id))
            except Exception as error:  # whatever it is, the other restaurants go on
                if isinstance(error, AiLimitReached):  # the others would fail too
                    limit_used.set()
                log.debug("%s", summary.name, exc_info=True)
                result, line = "failed", f"error: {str(error) or type(error).__name__}"
                failures.append(error_name(error))
            report(f"{summary.name}: {line}")
            return result

        with ThreadPoolExecutor(self._workers) as pool:
            results = Counter(pool.map(read, self._due(city)[:limit]))
        return Totals(results, Counter(failures))

    def _due(self, city: City | None) -> list[Summary]:
        now = self._clock()
        due = [one for one in self._restaurants.summaries(city) if one.is_due(now)]
        return sorted(due, key=lambda one: (one.waiting_since, one.id))


def _describe(checked: Checked) -> tuple[str, str]:
    if checked.outcome is Outcome.LATE:
        return NOT_READ, "it was changed while we read its menu"
    match checked.restaurant.status:
        case Ready() if checked.outcome is Outcome.NOTHING_READ:
            return "failed", "can't read the menu, the old dishes stay"
        case Ready():
            return checked.outcome.name.lower(), f"{checked.restaurant.dish_count} dishes"
        case NoMenu():
            return "without a menu", "no menu"
        case Blocked():
            return "blocked", "robots.txt does not allow us"
        case Unreachable():
            return "unreachable", "the website is down, we try again next time"
        case WebsiteGone():
            return "gone", "the website does not exist any more"
        case NeverChecked() | CheckFailed():
            raise AssertionError(f"a check can't end as {checked.restaurant.status}")
