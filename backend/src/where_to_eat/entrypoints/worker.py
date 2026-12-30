import logging
import os
import signal
from threading import Event

from where_to_eat.adapters.postgres.database import migrate
from where_to_eat.entrypoints.application import Application
from where_to_eat.entrypoints.logs import start_logs
from where_to_eat.entrypoints.settings import Settings

log = logging.getLogger(__name__)


def main() -> None:
    start_logs()
    stop = Event()
    for ask in (signal.SIGTERM, signal.SIGINT):
        signal.signal(ask, lambda *_: stop.set())
    settings = Settings.read(os.environ)  # noqa: TID251
    migrate(settings.database_url)
    application = Application(settings)
    try:
        log.info("The worker has started")
        application.work(stop)
        log.info("The worker was asked to stop, and has finished what it was doing")
    finally:
        application.close()
