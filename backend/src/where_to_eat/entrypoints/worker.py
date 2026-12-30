import logging
import os
import signal
from threading import Event

from where_to_eat.adapters.postgres.database import migrate
from where_to_eat.entrypoints.application import Application
from where_to_eat.entrypoints.settings import Settings

log = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("where_to_eat").setLevel(logging.INFO)
    stop = Event()
    for ask in (signal.SIGTERM, signal.SIGINT):
        signal.signal(ask, lambda *_: stop.set())
    settings = Settings.read(os.environ)  # noqa: TID251
    migrate(settings.database_url)
    application = Application(settings)
    try:
        log.info("The worker has started")
        application.work(stop)
    finally:
        application.close()
