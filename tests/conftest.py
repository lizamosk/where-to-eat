"""Postgres in Docker, and no other connections: a forgotten fake fails instead of calling Google or the AI."""

import os
import socket
from pathlib import Path

import pytest
from pydantic_ai import models
from testcontainers.community.postgres import PostgresContainer

models.ALLOW_MODEL_REQUESTS = False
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
    """The address of a new, empty Postgres."""
    with PostgresContainer("postgres:18-alpine", driver=None) as container:
        yield container.get_connection_url()


@pytest.fixture(scope="session")
def schema(postgres):
    import db

    os.environ["DATABASE_URL"] = postgres
    db.create_tables()


@pytest.fixture(autouse=True)
def empty_database(schema, tmp_path, monkeypatch):
    import db
    import overture
    from helpers import finish

    db.sql("TRUNCATE restaurants, searches, usage CASCADE")
    monkeypatch.setattr(overture, "FILE", tmp_path / "overture.db")
    yield
    finish()  # before the fakes are removed
