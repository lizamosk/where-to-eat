import logging
import socket


def start_logs() -> None:
    logging.basicConfig(
        level=logging.WARNING,
        format=f"%(asctime)s %(levelname)s {socket.gethostname()} %(threadName)s %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )
    logging.getLogger("where_to_eat").setLevel(logging.INFO)
