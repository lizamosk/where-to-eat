"""Chains: which of the menus on a website are of our branch."""

from collections.abc import Sequence, Set
from dataclasses import dataclass
from urllib.parse import urlsplit

from where_to_eat.domain.names import letters, long_words, words
from where_to_eat.domain.page import (
    Page,
    is_side_menu,
    is_translation,
    menu_links,
    path_of,
)

MAX_MENUS = 4


@dataclass(frozen=True, slots=True)
class Branch:
    name: str
    city: str
    street: str | None = None
    # Only of the same country: abroad, "essen" or "split" are usually just words
    cities: tuple[str, ...] = ()
    streets: tuple[str, ...] = ()  # of all restaurants in the city

    def names_our_city(self, url: str) -> bool:
        return not long_words(self.city).isdisjoint(words(path_of(url)))

    def own_links(self, links: Sequence[str]) -> list[str]:
        if len(links) < 2:
            return list(links)
        here = long_words(f"{self.city} {self.street or ''}")
        ours = here | long_words(self.name)
        cities = set().union(*map(long_words, self.cities)) - ours
        paths = {url: words(path_of(url)) for url in links}
        skip = {url for url, path in paths.items() if not cities.isdisjoint(path) and not self.names_our_city(url)}
        if others := _in_place_of_ours(list(paths.values()), ours, here):
            places = cities.union(*map(long_words, self.streets)) - ours
            branches = [f" {' '.join(middle)} " for middle in others if not places.isdisjoint(middle)]
            skip |= {url for url, path in paths.items() if any(b in f" {' '.join(path)} " for b in branches)}
        kept = [url for url in links if url not in skip] or links
        return sorted(kept, key=lambda url: not self.names_our_city(url))

    def own_page(self, page: Page) -> str | None:
        """The link to our branch on the website of a chain."""

        def address(url: str) -> tuple[str, str]:
            return urlsplit(url).netloc.removeprefix("www."), urlsplit(url).path.rstrip("/")

        name = letters(self.name)
        for link in page.links:
            same_site = address(link.url)[0] == address(page.url)[0] and address(link.url) != address(page.url)
            if same_site and name and any(name in letters(text) for text in (path_of(link.url), link.text)):
                return link.url
        return None

    def menus_on(self, page: Page) -> list[str]:
        """Links to all menus: each once, not in every language. Side menus only if there is nothing else."""
        links = menu_links(page)
        everyday = [url for url in links if not is_side_menu(url)]
        result: list[str] = []
        for url in self.own_links(everyday or links):
            if not is_translation(url, result):
                result.append(url)
        return result[:MAX_MENUS]

    def further_links(self, links: Sequence[str], tried: Set[str], *, has_dishes: bool = False) -> list[str]:
        """From pages with only a few dishes: /carta often only links to the menus. Nothing that we tried before.

        If they have no dishes and there is nothing else: a translation of one that we tried.
        """
        seen = {url.rstrip("/") for url in tried}
        result: list[str] = []
        translations: list[str] = []
        for url in self.own_links(list(dict.fromkeys(links))):
            if url.rstrip("/") in seen or is_side_menu(url) or is_translation(url, result):
                continue
            seen.add(url.rstrip("/"))
            # In Valencia /carta/valencia is our branch, not /carta in the Valencian language
            is_translated = is_translation(url, tried) and not self.names_our_city(url)
            (translations if is_translated else result).append(url)
            if len(result) == MAX_MENUS:
                break
        return result or ([] if has_dishes else translations[:1])


def _in_place_of_ours(paths: Sequence[list[str]], ours: Set[str], here: Set[str]) -> set[tuple[str, ...]]:
    """/beach/carta is ours, so in /aragon/carta the "aragon" can be another branch."""
    others: set[tuple[str, ...]] = set()
    for path in paths:
        for i, word in enumerate(path):
            if word not in ours:
                continue
            start, end = path[:i], path[i + 1 :]
            for other in paths:
                middle = other[len(start) : len(other) - len(end)]
                same_around = other[: len(start)] == start and other[len(other) - len(end) :] == end
                if same_around and middle and (here | {word}).isdisjoint(middle):
                    others.add(tuple(middle))
    return others
