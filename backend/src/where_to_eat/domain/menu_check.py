from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import Enum, auto
from uuid import UUID

from where_to_eat.domain.branches import Branch
from where_to_eat.domain.menu import Menu, has_few_dishes, is_in_foreign_money, without_repeats
from where_to_eat.domain.page import Candidate, is_not_a_menu_link, without_repeated_files
from where_to_eat.domain.restaurant import Problem, Restaurant


class Outcome(Enum):
    READ = auto()
    UNCHANGED = auto()
    NOTHING_READ = auto()  # old menus stay
    LATE = auto()  # changed during the check, so nothing is saved


@dataclass(frozen=True, slots=True)
class MenuFound:
    menu: Menu
    restaurant_name: str | None = None


@dataclass(frozen=True, slots=True)
class NotAMenu:
    page_hash: str


@dataclass(frozen=True, slots=True)
class PageUnreadable:
    problem: Problem | None  # None: nothing is wrong with the whole website


@dataclass(frozen=True, slots=True)
class ReaderFailed:
    """The AI's error or our own, not the website's."""

    error: Exception
    is_ai_limit: bool


type Answer = MenuFound | NotAMenu | PageUnreadable | ReaderFailed


@dataclass(frozen=True, slots=True)
class PageGroup:
    menus: tuple[Menu, ...] = ()
    links: tuple[str, ...] = ()
    is_read: bool = False  # at least one menu now, not only old ones


@dataclass(frozen=True, slots=True, kw_only=True)
class MenuCheck:
    restaurant: Restaurant
    branch: Branch
    pages_without_menu: frozenset[str]
    found: tuple[Menu, ...] = ()
    group: PageGroup = PageGroup()
    problems: frozenset[Problem] = frozenset()
    failure: ReaderFailed | None = None
    tried_urls: frozenset[str] = frozenset()
    seen_hashes: frozenset[str] = frozenset()
    names_by_menu: Mapping[UUID, str] = field(default_factory=dict)

    @classmethod
    def start(cls, restaurant: Restaurant, branch: Branch) -> MenuCheck:
        return cls(restaurant=restaurant, branch=branch, pages_without_menu=restaurant.pages_without_menu)

    @property
    def is_over(self) -> bool:
        return self.failure is not None or not has_few_dishes(self.found)

    @property
    def saved_links(self) -> list[str]:
        """Only when the website led to no menu: an address that it no longer links must not come back."""
        return [] if self.found else [menu.url for menu in self.restaurant.menus]

    def untried(self, links: Iterable[str]) -> list[str]:
        if self.is_over:
            return []
        return [url for url in dict.fromkeys(links) if url not in self.tried_urls and not is_not_a_menu_link(url)]

    def further_links(self) -> list[str]:
        if not has_few_dishes([*self.found, *self.group.menus]):
            return []
        return self.branch.further_links(self.group.links, self.tried_urls)

    def known_answer(self, page_hash: str, url: str) -> Answer | None:
        """An unchanged page must be read again if another model or instructions read it."""
        for menu in self.restaurant.menus:
            if menu.page_hash == page_hash and menu.is_current:
                return MenuFound(replace(menu, url=url))
        return NotAMenu(page_hash) if page_hash in self.pages_without_menu else None

    def with_problem(self, problem: Problem | None) -> MenuCheck:
        return replace(self, problems=self.problems | {problem}) if problem else self

    def with_pages(self, urls: Iterable[str], opened: Sequence[Candidate]) -> tuple[MenuCheck, dict[str, Candidate]]:
        """And the new pages by hash. The same text at another address is nothing new, and not paid again."""
        new: dict[str, Candidate] = {}
        for page in without_repeated_files(opened):
            if (page_hash := page.hash) not in self.seen_hashes:
                new.setdefault(page_hash, page)
        links = (link for page in opened for link in page.links)
        check = replace(
            self,
            tried_urls=self.tried_urls.union(urls),
            seen_hashes=self.seen_hashes.union(new),
            group=replace(self.group, links=(*self.group.links, *links)),
        )
        is_incomplete = any(page.is_incomplete for page in new.values())
        return check.with_problem(Problem.DOWN if is_incomplete else None), new

    def answer(self, menu: Menu, restaurant_name: str | None) -> Answer:
        if is_in_foreign_money(menu.dishes, self.restaurant.city.country):
            return NotAMenu(menu.page_hash)
        return MenuFound(menu, restaurant_name)

    def learn(self, urls: Iterable[str], answers: Mapping[str, Answer]) -> MenuCheck:
        check = self
        for url in urls:
            if answer := answers.get(url):
                check = check._learn(url, answer)
        return check

    def _learn(self, url: str, answer: Answer) -> MenuCheck:
        group = self.group
        match answer:
            case MenuFound(menu, name):
                names = {**self.names_by_menu, menu.id: name} if name else self.names_by_menu
                return replace(
                    self, group=replace(group, menus=(*group.menus, menu), is_read=True), names_by_menu=names
                )
            case NotAMenu(page_hash):
                return replace(self, pages_without_menu=self.pages_without_menu | {page_hash})
            case PageUnreadable(problem):
                check = self.with_problem(problem)
            case ReaderFailed():
                check = replace(self, failure=answer)
        old = [menu for menu in self.restaurant.menus if menu.url == url]  # better than nothing
        return replace(check, group=replace(group, menus=(*group.menus, *old)))

    def finish_group(self) -> MenuCheck:
        found = without_repeats([*self.found, *self.group.menus]) if self.group.is_read else self.found
        return replace(self, found=found, group=PageGroup())

    @property
    def error(self) -> Exception | None:
        """With the AI limit used, a tiny menu is not final: the check fails, and is done again."""
        if self.failure and (not self.found or (self.failure.is_ai_limit and has_few_dishes(self.found))):
            return self.failure.error
        return None

    @property
    def outcome(self) -> Outcome:
        if not self.found:
            return Outcome.NOTHING_READ
        old = {menu.id for menu in self.restaurant.menus}
        return Outcome.UNCHANGED if all(menu.id in old for menu in self.found) else Outcome.READ

    def finish(self, started_at: datetime) -> Restaurant:
        return self.restaurant.finish_check(started_at, self.found, self.pages_without_menu, self.problems)

    def better_named(self, restaurant: Restaurant) -> Restaurant:
        return restaurant.with_name_from(
            self.names_by_menu[menu.id] for menu in self.found if menu.id in self.names_by_menu
        )
