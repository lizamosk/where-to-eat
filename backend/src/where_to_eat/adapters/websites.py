import ipaddress
import socket
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from functools import lru_cache
from time import monotonic
from urllib.parse import parse_qs, urljoin, urlsplit

import httpcore2
import httpx2
from bs4 import BeautifulSoup, Tag
from protego import Protego

from where_to_eat.domain.page import File, FileLink, Link, Page

AGENT = "where-to-eat/0.1 (+https://github.com/lizamosk/where-to-eat)"
MAX_BYTES = 30_000_000
MAX_RULES = 500_000
TEMPORARY = (408, 425, 429)
REFUSED = (401, 403, 451)
ADDRESSES = ("href", "data-uro-original", "data-src", "data-lazy-src", "data", "src")  # the big picture first

type Resolve = Callable[[str], list[str]]


class WebsiteError(Exception):
    pass


class NotAllowed(WebsiteError):
    """By robots.txt, or by the server."""


class PageMissing(WebsiteError):
    pass


class SiteDown(WebsiteError):
    """It can work later: no answer, or a server error."""


class NoDomain(SiteDown):
    pass


def addresses_of(host: str) -> list[str]:
    return [str(info[4][0]) for info in socket.getaddrinfo(host, None)]


class Websites:
    def __init__(
        self,
        transport: httpx2.BaseTransport | None = None,
        resolve: Resolve = addresses_of,
        max_seconds: float = 300,
    ) -> None:
        self._resolve = resolve
        self._max_seconds = max_seconds
        self._rules = lru_cache(maxsize=100)(self._ask_rules)
        self._http = httpx2.Client(
            transport=transport,
            follow_redirects=True,
            timeout=20,
            headers={"User-Agent": AGENT},
            event_hooks={"request": [self._only_public, self._only_allowed]},
        )

    def open(self, url: str) -> Page | File:
        try:
            address, kind, body = self._download(url)
        except httpx2.HTTPStatusError as error:
            raise _bad_status(error) from error
        except socket.gaierror as error:
            raise (NoDomain if error.errno == socket.EAI_NONAME else SiteDown)(f"{url}: {error}") from error
        except httpx2.UnsupportedProtocol as error:
            raise WebsiteError(f"{url}: {error}") from error
        except httpx2.TransportError as error:
            raise SiteDown(f"{url}: {str(error) or type(error).__name__}") from error
        except (httpx2.HTTPError, httpx2.InvalidURL, ValueError, OSError) as error:
            raise WebsiteError(f"{url}: {error}") from error
        return parse_page(body, address) if kind == "text/html" else File(kind, body)

    def _download(self, url: str) -> tuple[str, str, bytes]:
        with self._http.stream("GET", url) as response:
            response.raise_for_status()
            body = self._beginning(response, MAX_BYTES)
            if len(body) > MAX_BYTES:
                raise ValueError("the file is too big")
            kind = response.headers.get("content-type", "").split(";")[0]
            if b"%PDF-" in body[:1024]:  # some servers send PDFs with a wrong type
                kind = "application/pdf"
            return str(response.url), kind, body

    def _beginning(self, response: httpx2.Response, limit: int) -> bytes:
        """Stops soon after the limit, so a longer answer is a bit longer than the limit."""
        end = monotonic() + self._max_seconds
        body = bytearray()
        for chunk in response.iter_bytes():
            body += chunk
            if len(body) > limit:
                break
            if monotonic() > end:  # the timeout of the client is only for each part
                raise httpx2.ReadTimeout("the website is too slow", request=response.request)
        return bytes(body)

    def _only_public(self, request: httpx2.Request) -> None:
        """Links come from the internet, so they must not lead into our own network."""
        for address in self._resolve(request.url.host):
            if not ipaddress.ip_address(address).is_global:
                raise WebsiteError(f"Blocked address: {request.url}")
        request.extensions["trace"] = _check_connection

    def _only_allowed(self, request: httpx2.Request) -> None:
        url = request.url
        if "robots" in request.extensions:  # also where robots.txt redirects to
            return
        rules = self._rules(f"{url.scheme}://{url.netloc.decode()}", datetime.now(UTC).date())
        if not rules.can_fetch(str(url), AGENT):
            raise NotAllowed(f"robots.txt does not allow {url}")

    def _ask_rules(self, site: str, _day: date) -> Protego:
        """Asked once a day. No file: everything is allowed. A server error: we don't know, so we don't read."""
        with self._http.stream("GET", f"{site}/robots.txt", extensions={"robots": True}) as response:
            if response.status_code >= 500:
                response.raise_for_status()
            body = self._beginning(response, MAX_RULES) if response.is_success else b""
        return Protego.parse(body[:MAX_RULES].decode("utf-8-sig", "replace"))


def _check_connection(event: str, info: Mapping[str, object]) -> None:
    """Before anything is sent: the host can have another address now than when we checked it."""
    stream = info.get("return_value")
    if event == "connection.connect_tcp.complete" and isinstance(stream, httpcore2.NetworkStream):
        address = stream.get_extra_info("server_addr")[0]
        if not ipaddress.ip_address(address).is_global:
            stream.close()
            raise WebsiteError(f"Blocked address: {address}")


def _bad_status(error: httpx2.HTTPStatusError) -> WebsiteError:
    status = error.response.status_code
    message = f"{error.request.url}: {status}"
    if status in (404, 410):
        return PageMissing(message)
    if status in REFUSED:
        return NotAllowed(message)
    return SiteDown(message) if status >= 500 or status in TEMPORARY else WebsiteError(message)


def parse_page(html: bytes, url: str) -> Page:
    soup = BeautifulSoup(html, "html.parser")
    links = [
        Link(address, tag.get_text(" ")) for tag in soup.find_all(["a", "iframe"]) if (address := _address(tag, url))
    ]
    files = [
        FileLink(address, f"{tag.get('alt', '')} {tag.get_text(' ')}", is_picture=tag.name == "img")
        for tag in soup.find_all(["a", "img", "iframe", "embed", "object"])
        if (address := _address(tag, url))
    ]
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    return Page(url, "\n".join(soup.stripped_strings), tuple(links), tuple(files))


def _address(tag: Tag, base: str) -> str | None:
    value = next((str(tag[name]) for name in ADDRESSES if tag.get(name)), None)
    if value is None or "\0" in value:  # Postgres can't save it
        return None
    try:
        address = urljoin(base, value).split("#")[0]
        parts = urlsplit(address)
        if parts.hostname == "docs.google.com" and (shown := parse_qs(parts.query).get("url")):  # a viewer of PDFs
            address = shown[0]
    except ValueError:
        return None
    return address if address.startswith(("https://", "http://")) else None
