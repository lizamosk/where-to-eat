import argparse
import logging
import os
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from where_to_eat.adapters.overture import SOURCE, read_places
from where_to_eat.adapters.postgres.database import migrate
from where_to_eat.entrypoints.application import Application
from where_to_eat.entrypoints.settings import Settings


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="where-to-eat")
    jobs = root.add_subparsers(dest="job", required=True)
    download = jobs.add_parser("download-overture", help="Saves the newest places of Overture Maps to a file")
    download.add_argument("file", type=Path)
    places = jobs.add_parser("import-overture", help="Copies restaurants from this file, without their menus")
    places.add_argument("file", type=Path)
    menus = jobs.add_parser("read-menus", help="Reads menus that are new, old or failed before")
    menus.add_argument("--city", help="Only of this city")
    menus.add_argument("--limit", type=int, help="At most this many restaurants")
    return root


def run(arguments: argparse.Namespace, application: Application) -> int:
    if arguments.job == "import-overture":
        with application.run_job(arguments.job) as facts:
            counts = application.import_places(SOURCE, read_places(arguments.file))
            facts["counts"] = asdict(counts)
        print(
            f"{counts.new} new, {counts.merged} merged, {counts.known} known, {counts.new_website} new website, "
            f"{counts.removed} removed"
        )
        return 0
    city = application.cities.find(arguments.city) if arguments.city else None
    if arguments.city and not city:
        print(f"We don't have the city {arguments.city}", file=sys.stderr)
        return 2
    with application.run_job(arguments.job) as facts:
        totals = application.read_menus(lambda line: print(line, flush=True), city, arguments.limit)
        facts |= {"counts": totals.by_result, "errors": totals.by_error}
    print(", ".join(f"{count} {result}" for result, count in totals.by_result.most_common()) or "nothing to read")
    return 1 if totals.by_result["failed"] else 0


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    arguments = parser().parse_args(argv)
    if arguments.job == "download-overture":
        from where_to_eat.adapters.overture_download import download  # noqa: PLC0415 - heavy, only this job needs it

        print(download(arguments.file))
        return 0
    settings = Settings.read(os.environ)  # noqa: TID251
    migrate(settings.database_url)
    application = Application(settings)
    try:
        return run(arguments, application)
    finally:
        application.close()
