import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict
from threading import Event

from where_to_eat.application.import_places import ImportPlaces
from where_to_eat.application.read_menus import ReadMenus
from where_to_eat.application.run_job import RunJob
from where_to_eat.domain.listing import Listing

log = logging.getLogger(__name__)
PAUSE = 60 * 60  # seconds
BATCH = 50  # restaurants

type Sources = Mapping[str, Callable[[], Iterable[Listing]]]


class Work:
    def __init__(
        self,
        sources: Sources,
        import_places: ImportPlaces,
        read_menus: ReadMenus,
        run_job: RunJob,
    ) -> None:
        self._sources = sources
        self._import_places = import_places
        self._read_menus = read_menus
        self._run_job = run_job

    def __call__(self, stop: Event) -> None:
        while not stop.is_set():
            self._import()
            if not self._read_batch(stop):
                log.info("Nothing to do now, or nothing works: waiting an hour")
                stop.wait(PAUSE)

    def _import(self) -> None:
        for source, read in self._sources.items():
            if not self._import_places.start(source):
                continue
            try:
                with self._run_job(f"import-{source}") as facts:
                    counts = self._import_places(source, read())
                    facts["counts"] = asdict(counts)
                log.info(
                    f"{source}: {counts.new} new, {counts.merged} merged, {counts.known} known, "
                    f"{counts.new_website} new website, {counts.deleted} deleted"
                )
            except Exception:  # the menus and the other sources go on
                log.exception("Could not import %s", source)

    def _read_batch(self, stop: Event) -> bool:
        batch = self._read_menus.due()[:BATCH]
        if not batch:
            return False
        with self._run_job("read-menus") as facts:
            totals = self._read_menus(batch, log.info, stop)
            facts |= {"counts": totals.by_result, "errors": totals.by_error}
        return totals.has_progress
