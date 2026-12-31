import logging
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from threading import Event

from where_to_eat.adapters.ai import Ai, AiLimitReached
from where_to_eat.adapters.postgres.restaurants import Restaurants, StaleRestaurant
from where_to_eat.application.check_restaurant import Checked, CheckRestaurant
from where_to_eat.domain.history import error_name
from where_to_eat.domain.restaurant import DOWN, Failed, Found, Reason, Summary

log = logging.getLogger(__name__)
NOT_READ = "not read"
WITHOUT_MENU = {
    Reason.NO_DOMAIN: "the website has no domain",
    Reason.BLOCKED: "the website does not allow us",
    Reason.UNREACHABLE: "the website is down",
    Reason.PAGE_MISSING: "the page of the website does not open",
    Reason.NO_MENU: "no menu",
}


@dataclass(frozen=True, slots=True)
class Totals:
    by_result: Counter[str]
    by_error: Counter[str]
    is_limit_used: bool
    cost: Decimal  # US dollars
    repeated_menus: int

    @property
    def has_progress(self) -> bool:
        """False: something is wrong with the AI, the internet or us, or the money of today is used."""
        if self.is_limit_used:
            return False
        return not self.by_result.keys() <= {"failed", NOT_READ, *(reason.value for reason in DOWN)}


class ReadMenus:
    def __init__(
        self,
        restaurants: Restaurants,
        check: CheckRestaurant,
        reader: Ai,
        clock: Callable[[], datetime],
        workers: int,
    ) -> None:
        self._restaurants = restaurants
        self._check = check
        self._reader = reader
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
        repeated: list[int] = []
        cost_before = self._reader.cost

        def read(summary: Summary) -> str:
            if limit_used.is_set() or stop.is_set():
                return NOT_READ
            try:
                checked = self._check(summary.id, summary.version)
                result, line = _describe(checked)
                repeated.append(checked.repeated_menus)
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
        cost = self._reader.cost - cost_before
        return Totals(results, Counter(failures), limit_used.is_set(), cost, sum(repeated))


def _describe(checked: Checked) -> tuple[str, str]:
    match checked.restaurant.last_check:
        case Found():
            return checked.outcome.name.lower(), f"{checked.restaurant.dish_count} dishes"
        case Failed(reason=reason) if reason in WITHOUT_MENU:
            old = ", the old dishes stay" if checked.restaurant.menus else ""
            return reason.value, WITHOUT_MENU[reason] + old
        case check:
            raise AssertionError(f"a check can't end as {check}")
