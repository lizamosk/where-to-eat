import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx2
import pytest

from tests.fakes import FakeWeb
from where_to_eat.adapters.websites import NoDomain, SiteDown, WebsiteError, Websites


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "10.0.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "::1", "fd00::1", "0.0.0.0"]
)
def test_our_own_network_is_never_opened(address):
    """Links come from the internet. One private address of many is enough."""
    web = FakeWeb()
    web.pages = {"/": "secret"}
    with pytest.raises(WebsiteError, match="Blocked address"):
        Websites(web, lambda _: ["93.184.216.34", address]).open("https://a.example/")
    assert not web.asked


def test_redirect_into_our_network():
    web = FakeWeb()
    web.pages = {"/": "->https://nas.example/", "https://nas.example/": "secret"}
    hosts = {"a.example": ["93.184.216.34"], "nas.example": ["192.168.1.1"]}
    with pytest.raises(WebsiteError, match="Blocked address"):
        Websites(web, hosts.__getitem__).open("https://a.example/")


def test_address_that_changes_after_the_check():
    """Its owner answers the check with a public address, and the connection with ours."""
    asked = []

    class Nas(BaseHTTPRequestHandler):
        def handle(self):
            asked.append(self.rfile.readline())

    with HTTPServer(("127.0.0.1", 0), Nas) as nas:
        threading.Thread(target=nas.serve_forever, daemon=True).start()
        with pytest.raises(WebsiteError, match="Blocked address"):
            Websites(resolve=lambda _: ["93.184.216.34"]).open(f"http://localhost:{nas.server_port}/")
        nas.shutdown()
    assert not any(asked)


def test_real_lookup_is_the_default():
    with pytest.raises(WebsiteError, match="Blocked address"):
        Websites(FakeWeb()).open("http://localhost/")


@pytest.mark.parametrize("url", ["ftp://a.example/", "https://", "https://[bad", "nothing"])
def test_bad_addresses(url):
    with pytest.raises(WebsiteError) as caught:
        Websites(FakeWeb(), lambda _: ["93.184.216.34"]).open(url)
    assert not isinstance(caught.value, NoDomain)


def test_file_that_is_too_big():
    web = FakeWeb()
    web.pages = {"/": b"x" * 30_000_001}
    with pytest.raises(WebsiteError, match="too big"):
        Websites(web, lambda _: ["93.184.216.34"]).open("https://a.example/")


def endless(sent):
    while True:
        sent.append(1)
        assert len(sent) < 100, "it reads everything"
        yield b"#" * 100_000


def test_robots_txt_without_an_end():
    web, sent = FakeWeb(), []
    web.pages = {"/": "menu", "/robots.txt": lambda: httpx2.Response(200, content=endless(sent))}
    assert Websites(web, lambda _: ["93.184.216.34"]).open("https://a.example/").text == "menu"


def test_website_that_is_too_slow():
    web = FakeWeb()
    web.pages = {"/": "menu"}
    with pytest.raises(SiteDown, match="too slow"):
        Websites(web, lambda _: ["93.184.216.34"], max_seconds=0).open("https://a.example/")
