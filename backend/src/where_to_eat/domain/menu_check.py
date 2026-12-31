from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum, auto
from uuid import UUID

from where_to_eat.domain.branches import Branch
from where_to_eat.domain.menu import Menu, has_few_dishes, is_in_foreign_money, without_repeats
from where_to_eat.domain.page import Candidate, is_not_a_menu_link, without_repeated_files
from where_to_eat.domain.restaurant import Reason, Restaurant


class Outcome(Enum):
    READ = auto()
    UNCHANGED = auto()
    NOTHING_READ = auto()  # old menus stay


@dataclass(frozen=True, slots=True)
class MenuFound:
    menu: Menu
    restaurant_name: str | None = None
    is_paid: bool = False  # the AI has read it now


@dataclass(frozen=True, slots=True)
class NotAMenu:
    page_hash: str


@dataclass(frozen=True, slots=True)
class PageUnreadable:
    reason: Reason
    error: str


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
    problems: Mapping[Reason, str] = field(default_factory=dict)
    failure: ReaderFailed | None = None
    tried_urls: frozenset[str] = frozenset()
    seen_hashes: frozenset[str] = frozenset()
    names_by_menu: Mapping[UUID, str] = field(default_factory=dict)
    paid: frozenset[UUID] = frozenset()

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
        has_dishes = bool(self.found or self.group.menus)
        return self.branch.further_links(self.group.links, self.tried_urls, has_dishes=has_dishes)

    def known_answer(self, page_hash: str, url: str) -> Answer | None:
        """An unchanged page must be read again if another model or instructions read it."""
        for menu in self.restaurant.menus:
            if menu.page_hash == page_hash and menu.is_current:
                return MenuFound(replace(menu, url=url))
        return None

    def with_problem(self, reason: Reason, error: str) -> MenuCheck:
        return replace(self, problems={reason: error, **self.problems})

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
        for page in new.values():
            if page.is_incomplete:
                check = check.with_problem(Reason.UNREACHABLE, f"{page.url}: a file does not open")
        return check, new

    def answer(self, menu: Menu, restaurant_name: str | None, *, is_paid: bool = False) -> Answer:
        if is_in_foreign_money(menu.dishes, self.restaurant.city.country):
            return NotAMenu(menu.page_hash)
        return MenuFound(menu, restaurant_name, is_paid)

    def learn(self, urls: Iterable[str], answers: Mapping[str, Answer]) -> MenuCheck:
        check = self
        for url in urls:
            if answer := answers.get(url):
                check = check._learn(url, answer)
        return check

    def _learn(self, url: str, answer: Answer) -> MenuCheck:
        group = self.group
        match answer:
            case MenuFound(menu, name, is_paid):
                names = {**self.names_by_menu, menu.id: name} if name else self.names_by_menu
                return replace(
                    self,
                    group=replace(group, menus=(*group.menus, menu), is_read=True),
                    names_by_menu=names,
                    paid=self.paid | {menu.id} if is_paid else self.paid,
                )
            case NotAMenu(page_hash):
                return replace(self, pages_without_menu=self.pages_without_menu | {page_hash})
            case PageUnreadable(reason, error):
                check = self.with_problem(reason, error)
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

    @property
    def repeated_menus(self) -> int:
        """Paid but not saved, so paid again at the next check."""
        return len(self.paid - {menu.id for menu in self.found})

    def finish(self) -> Restaurant:
        return self.restaurant.finish_check(self.found, self.pages_without_menu, self.problems)

    def better_named(self, restaurant: Restaurant) -> Restaurant:
        return restaurant.with_name_from(
            self.names_by_menu[menu.id] for menu in self.found if menu.id in self.names_by_menu
        )
