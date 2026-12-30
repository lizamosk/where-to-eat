"""Postgres in Docker, and no other connections: a forgotten fake fails instead of calling the AI."""

import os
import re
import socket
from pathlib import Path

import psycopg
import pytest
from testcontainers.community.postgres import PostgresContainer

from tests.world import MIGRATIONS, World
from where_to_eat.adapters.postgres.database import migrate

COMPOSE = Path(__file__).parents[2] / "compose.yaml"
[POSTGRES] = re.findall(r"image: (postgres:.*)", COMPOSE.read_text())
COLIMA = Path.home() / ".colima/default/docker.sock"
if "DOCKER_HOST" not in os.environ and COLIMA.exists():  # Docker on a Mac. In the cloud its socket is the usual one
    os.environ["DOCKER_HOST"] = f"unix://{COLIMA}"
    os.environ["TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE"] = "/var/run/docker.sock"

real_connect, real_getaddrinfo = socket.socket.connect, socket.getaddrinfo
LOCAL = ("localhost", "127.0.0.1", "::1")


def connect(self, address):
    if self.family != socket.AF_UNIX and address[0] not in LOCAL:
        raise AssertionError(f"A test tried to connect to {address}")
    return real_connect(self, address)


def getaddrinfo(host, *args, **kwargs):
    if host not in LOCAL:
        raise AssertionError(f"A test looked for {host}")
    return real_getaddrinfo(host, *args, **kwargs)


socket.socket.connect, socket.getaddrinfo = connect, getaddrinfo


@pytest.fixture(scope="session")
def postgres():
    with PostgresContainer(POSTGRES, driver=None) as container:
        yield container.get_connection_url()


@pytest.fixture(scope="session")
def database(postgres):
    migrate(postgres, MIGRATIONS)
    return postgres


@pytest.fixture
def world(database, tmp_path):
    with psycopg.connect(database) as conn:
        conn.execute("TRUNCATE restaurants, imports, searches, job_runs CASCADE")
    world = World(database, tmp_path)
    yield world
    world.close()


@pytest.fixture
def monkeypatch():
    pytest.fail("Don't patch our code: fake the outside world in tests/fakes.py")
