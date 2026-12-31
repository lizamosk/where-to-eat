import logging
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict
from datetime import datetime
from threading import Event

from where_to_eat.adapters.postgres.imports import Imports
from where_to_eat.application.import_places import ImportPlaces
from where_to_eat.application.read_menus import ReadMenus
from where_to_eat.application.run_job import RunJob
from where_to_eat.domain.listing import IMPORT_AGAIN_AFTER, RETRY_IMPORT_AFTER, Listing

log = logging.getLogger(__name__)
PAUSE = 60 * 60  # seconds
BATCH = 50  # restaurants

type ReadSource = Callable[[], Iterable[Listing]]
type Sources = Mapping[str, ReadSource]


class Work:
    def __init__(
        self,
        sources: Sources,
        imports: Imports,
        import_places: ImportPlaces,
        read_menus: ReadMenus,
        run_job: RunJob,
        clock: Callable[[], datetime],
    ) -> None:
        self._sources = sources
        self._imports = imports
        self._import_places = import_places
        self._read_menus = read_menus
        self._run_job = run_job
        self._clock = clock

    def __call__(self, stop: Event) -> None:
        while not stop.is_set():
            for source, read in self._sources.items():
                self._import(source, read)
            if not self._read_batch(stop) and not stop.is_set():
                log.info("Nothing to do now, nothing works, or the AI limit is used: waiting an hour")
                stop.wait(PAUSE)

    def _import(self, source: str, read: ReadSource) -> None:
        now = self._clock()
        retry_at = now + RETRY_IMPORT_AFTER
        if not self._imports.start(source, now, next_at=retry_at):
            log.info(
                f"{source}: import skipped, another worker has taken it or it is not time yet: "
                f"not before {self._imports.next_at(source):%Y-%m-%d %H:%M %Z}"
            )
            return
        log.info(f"{source}: import started")
        try:
            with self._run_job(f"import-{source}") as facts:
                counts = self._import_places(source, read())
                facts["counts"] = asdict(counts)
                self._imports.finish(source, next_at=self._clock() + IMPORT_AGAIN_AFTER)
            log.info(
                f"{source}: import finished, {counts.new} new, {counts.merged} merged, {counts.known} known, "
                f"{counts.new_website} new website, {counts.deleted} deleted"
            )
        except Exception:  # the menus and the other sources go on
            log.exception(f"{source}: import failed, the next try is not before {retry_at:%Y-%m-%d %H:%M %Z}")

    def _read_batch(self, stop: Event) -> bool:
        due = self._read_menus.due()
        if not due:
            return False
        batch = due[:BATCH]
        states = Counter(type(one.last_check).__name__.lower() if one.last_check else "never checked" for one in batch)
        log.info(f"Reading menus of {len(batch)} of {len(due)} restaurants that are due: {_listed(states)}")
        with self._run_job("read-menus") as facts:
            totals = self._read_menus(batch, log.info, stop)
            facts |= {
                "counts": totals.by_result,
                "errors": totals.by_error,
                "cost_usd": str(totals.cost),
                "repeated_menus": totals.repeated_menus,
            }
        log.info(
            f"Menus: {_listed(totals.by_result)}. Errors: {_listed(totals.by_error) or 'none'}. Cost: ${totals.cost}"
        )
        return totals.can_go_on


def _listed(counts: Counter[str]) -> str:
    return ", ".join(f"{count} {name}" for name, count in counts.most_common())
