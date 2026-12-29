"""The outside world: restaurants' websites, the AI behind OpenRouter, and time. Everything else in tests is real."""

import asyncio
import json
import socket
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx2

SITE = "https://a.example"
FOOD = "<p>Sopa 5,50</p><p>Paella 14,00</p><p>Tortilla 7,00</p><p>Pollo 11,50</p><p>Flan 4,50</p>"
NO_DOMAIN = socket.gaierror(socket.EAI_NONAME, "no such address")


def links_to(*addresses):
    return "".join(f"<a href='{address}'>Carta</a>" for address in addresses)


class FakeWeb(httpx2.BaseTransport):
    """Pages by path, on every host. A page is HTML, "->address", bytes, a status, an error, or a function."""

    def __init__(self):
        self.pages = {}
        self.asked = []

    def handle_request(self, request):
        path = request.url.raw_path.decode()
        self.asked.append(path)
        page = self.pages.get(f"{request.url.scheme}://{request.url.host}{path}", self.pages.get(path, 404))
        if callable(page):
            page = page()
        if isinstance(page, Exception):
            raise page
        if isinstance(page, int):
            return httpx2.Response(page)
        if isinstance(page, bytes):  # no content type on purpose: some servers forget it
            return httpx2.Response(200, content=page)
        if page.startswith("->"):
            return httpx2.Response(302, headers={"location": page[2:]})
        return httpx2.Response(200, headers={"content-type": "text/html"}, text=page)


class FakeAi(httpx2.AsyncBaseTransport):
    """Speaks as OpenRouter. It reads menus like "Soup 5,50", one dish per line."""

    def __init__(self):
        self.menus = []  # what it was asked to read: text, or None for each picture
        self.searches = []
        self.read_menu = self.read_lines
        self.search = {"groups": [["soup"]], "main": "soup"}
        self.restaurant_name = None
        self.currency = "EUR"
        self.broken_by = None  # the limit is used when it sees this text
        self.gate = None  # an Event to wait for

    @staticmethod
    def dish(name, price=None, **more):
        blank = {"ingredients": [], "currency": None, "allergens": [], "diets": []}
        return blank | {"name": name, "name_original": name, "price": price} | more

    def read_lines(self, parts):
        lines = [line.rsplit(" ", 1) for part in parts if part for line in part.splitlines()]
        return [
            self.dish(line[0], float(line[1].replace(",", ".")), currency=self.currency)
            for line in lines
            if len(line) == 2 and "," in line[1]
        ]

    @property
    def read(self):
        return [parts[0].splitlines()[0].rsplit(" ", 1)[0] for parts in self.menus]

    async def handle_async_request(self, request):
        body = json.loads(await request.aread())
        content = body["messages"][-1]["content"]
        parts = [content] if isinstance(content, str) else [part.get("text") for part in content]
        if "restaurant menu" not in json.dumps(body["messages"][0]):
            self.searches.append(parts[0])
            blank = {"groups": [], "main": "", "wider": [], "diet": [], "cooking": [], "similar": []}
            return self.reply(self.search if isinstance(self.search, httpx2.Response) else blank | self.search)
        self.menus.append(parts)
        if self.gate:
            await asyncio.to_thread(self.gate.wait, 5)
        if self.broken_by and any(self.broken_by in part for part in parts if part):
            return httpx2.Response(402, json={"error": {"code": 402, "message": "Insufficient credits"}})
        answer = self.read_menu(parts)
        if isinstance(answer, httpx2.Response | str):
            return self.reply(answer)
        return self.reply({"dishes": answer, "language": "es", "restaurant_name": self.restaurant_name})

    @staticmethod
    def reply(answer):
        if isinstance(answer, httpx2.Response):
            return answer
        too_long = answer == "too long"
        reason = "length" if too_long else "stop"
        message = {"role": "assistant", "content": '{"dishes": [' if too_long else json.dumps(answer)}
        choice = {"index": 0, "finish_reason": reason, "native_finish_reason": reason, "message": message}
        usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
        head = {"id": "x", "object": "chat.completion", "created": 1, "model": "fake", "provider": "Fake"}
        return httpx2.Response(200, json=head | {"choices": [choice], "usage": usage})


class FakeClock:
    def __init__(self):
        self.now = datetime.now(UTC)
        self.lock = threading.Lock()

    def __call__(self):
        with self.lock:  # never the same moment twice
            self.now += timedelta(milliseconds=1)
            return self.now

    def later(self, **more: float):
        self.now += timedelta(**more)


def until(condition: Callable[[], object]):
    deadline = datetime.now(UTC) + timedelta(seconds=5)
    while not (result := condition()):
        assert datetime.now(UTC) < deadline, "it did not happen"
        threading.Event().wait(0.01)
    return result
