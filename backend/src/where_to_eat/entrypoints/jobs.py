import argparse
import logging
import os
import sys
from collections.abc import Sequence
from dataclasses import asdict

from where_to_eat.adapters.postgres.database import migrate
from where_to_eat.entrypoints.application import Application
from where_to_eat.entrypoints.settings import Settings


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="where-to-eat")
    jobs = root.add_subparsers(dest="job", required=True)
    jobs.add_parser("import-places", help="Copies restaurants from all sources, without their menus")
    menus = jobs.add_parser("read-menus", help="Reads menus that are new, old or failed before")
    menus.add_argument("--city", help="Only of this city")
    menus.add_argument("--limit", type=int, help="At most this many restaurants")
    return root


def run(arguments: argparse.Namespace, application: Application) -> int:
    if arguments.job == "import-places":
        for source, read in application.sources.items():
            with application.run_job(f"import-{source}") as facts:
                counts = application.import_places(source, read())
                facts["counts"] = asdict(counts)
            print(
                f"{source}: {counts.new} new, {counts.merged} merged, {counts.known} known, "
                f"{counts.new_website} new website, {counts.deleted} deleted"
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
    settings = Settings.read(os.environ)  # noqa: TID251
    migrate(settings.database_url)
    application = Application(settings)
    try:
        return run(arguments, application)
    finally:
        application.close()
