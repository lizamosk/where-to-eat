import logging
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from uuid import UUID, uuid7

from where_to_eat.adapters.ai import Ai, AiLimitReached, AnswerTooLong
from where_to_eat.adapters.pictures import as_pictures
from where_to_eat.adapters.postgres.locks import Locks
from where_to_eat.adapters.postgres.restaurants import DuplicateRestaurant, Restaurants, StaleRestaurant
from where_to_eat.adapters.websites import NoDomain, NotAllowed, PageMissing, SiteDown, WebsiteError, Websites
from where_to_eat.domain.branches import Branch
from where_to_eat.domain.history import error_name
from where_to_eat.domain.menu import TRUST_ADDRESS_FOR, Menu
from where_to_eat.domain.menu_check import (
    Answer,
    MenuCheck,
    MenuFound,
    NotAMenu,
    Outcome,
    PageUnreadable,
    ReaderFailed,
)
from where_to_eat.domain.page import (
    Candidate,
    File,
    Page,
    food_links,
    is_taken_over,
    menu_files,
    menu_links,
    parents,
)
from where_to_eat.domain.restaurant import Reason, Restaurant

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Checked:
    restaurant: Restaurant
    outcome: Outcome
    repeated_menus: int


@dataclass(frozen=True, slots=True)
class _ToRead:
    """A page for the AI. Without its files: they are up to 30 MB each, and the AI needs minutes."""

    url: str
    page_hash: str
    menu_id: UUID
    text: str
    pictures: list[bytes]


class CheckRestaurant:
    def __init__(
        self,
        restaurants: Restaurants,
        websites: Websites,
        reader: Ai,
        clock: Callable[[], datetime],
        locks: Locks,
    ) -> None:
        self._restaurants = restaurants
        self._websites = websites
        self._reader = reader
        self._clock = clock
        self._locks = locks

    def __call__(self, restaurant_id: UUID, seen_version: int) -> Checked:
        """`seen_version`: when it was chosen. StaleRestaurant: another check or an import was faster."""
        chosen = self._restaurants.get(restaurant_id)
        if chosen.version != seen_version:
            raise StaleRestaurant(chosen.name)
        restaurant = self._restaurants.save(chosen.start_check(self._clock()))
        # One check at a time for a website. Branches of a chain have the same menus,
        # so the second one finds the saved menu of the first and does not pay the AI again
        with self._locks.hold(restaurant.website_host or str(restaurant_id)):
            if self._restaurants.get(restaurant_id).version != restaurant.version:  # changed while we waited
                raise StaleRestaurant(restaurant.name)
            return self._check(restaurant)

    def _check(self, restaurant: Restaurant) -> Checked:
        check = MenuCheck.start(restaurant, self._restaurants.branch(restaurant))
        try:
            check, groups = self._website_groups(check)
            for links in groups:
                check = self._read_group(links, check)
            check = self._read_group(check.saved_links, check)
            if check.error:
                raise check.error
            done = self._restaurants.save(check.finish())
        except BaseException as error:
            is_ai_limit = isinstance(error, AiLimitReached)
            failed = restaurant.fail_check(check.pages_without_menu, error_name(error), is_ai_limit=is_ai_limit)
            with suppress(StaleRestaurant):
                self._restaurants.save(failed)
            raise
        return Checked(self._save_name(done, check), check.outcome, check.repeated_menus)

    def _save_name(self, restaurant: Restaurant, check: MenuCheck) -> Restaurant:
        named = check.better_named(restaurant)
        if named is restaurant:
            return restaurant
        try:
            return self._restaurants.save(named)
        except DuplicateRestaurant:
            log.warning("%s is also %s", restaurant.id, named.name)
            return restaurant
        except StaleRestaurant:  # its menu is saved, only the name is not
            return restaurant

    def _website_groups(self, check: MenuCheck) -> tuple[MenuCheck, list[list[str]]]:
        if not (site := check.restaurant.website):
            return check, []
        try:
            return check, self._menus_of(site, check.branch)
        except WebsiteError as error:
            log.warning("%s: can't open website: %s", check.restaurant.name, error)
            reason = Reason.NO_DOMAIN if isinstance(error, NoDomain) else _reason(error, Reason.PAGE_MISSING)
            return check.with_problem(reason, str(error)), []

    def _menus_of(self, site: str, branch: Branch) -> list[list[str]]:
        url, page = self._open_site(site, branch.name)
        if isinstance(page, File) or is_taken_over(page.text):
            return [[url]]
        if links := branch.menus_on(page):
            return [links, [page.url]]
        if ours := branch.own_page(page):
            try:
                our_page = self._websites.open(ours)
            except SiteDown:
                return [[ours], [page.url]]  # the reader fails too, and remembers that it is down
            except WebsiteError as error:
                log.warning("%s: can't open %s: %s", branch.name, ours, error)
            else:
                links = [] if isinstance(our_page, File) else branch.menus_on(our_page)
                return [links or [ours], [page.url]]
        for parent in parents(page.url, branch.name):
            with suppress(WebsiteError):
                above = self._websites.open(parent)
                if not isinstance(above, File) and (links := branch.menus_on(above)):
                    return [links, [page.url]]
        return [[page.url]]

    def _open_site(self, site: str, name: str) -> tuple[str, File | Page]:
        try:
            return site, self._websites.open(site)
        except PageMissing:  # the page moved, the site can still be there
            for parent in parents(site, name):
                with suppress(WebsiteError):
                    return parent, self._websites.open(parent)
            raise

    def _read_group(self, links: Sequence[str], check: MenuCheck) -> MenuCheck:
        if urls := check.untried(links):
            check = self._read_pages(urls, check)
            if further := check.further_links():
                check = self._read_pages(further, check)  # never the links of these
        return check.finish_group()

    def _read_pages(self, urls: Sequence[str], check: MenuCheck) -> MenuCheck:
        with ThreadPoolExecutor(len(urls)) as threads:
            check, answers, to_read = self._open_pages(threads, urls, check)
            readings = _in_threads(threads, lambda page: self._ask_ai(page, check), to_read)
        for page, answer in zip(to_read, readings, strict=True):
            answers[page.url] = answer
        paid = {answer.menu.id for answer in readings if isinstance(answer, MenuFound)}
        check = replace(check, paid=check.paid | paid)
        return check.learn(urls, {url: self._explained(url, answer, check) for url, answer in answers.items()})

    def _open_pages(
        self, threads: ThreadPoolExecutor, urls: Sequence[str], check: MenuCheck
    ) -> tuple[MenuCheck, dict[str, Answer | Exception], list[_ToRead]]:
        opened = _in_threads(threads, self._open, urls)
        if not all(isinstance(page, Exception) for page in opened):  # none opened: the site is down
            for i, page in enumerate(opened):
                if isinstance(page, SiteDown):  # again, alone: it can be slow
                    opened[i] = _attempt(self._open, urls[i])
        answers: dict[str, Answer | Exception] = {
            url: page for url, page in zip(urls, opened, strict=True) if isinstance(page, Exception)
        }
        check, new = check.with_pages(urls, [page for page in opened if isinstance(page, Candidate)])
        # Menus are sorted by ID, so in the order of the links
        pages = [(page, page_hash, uuid7()) for page_hash, page in new.items()]
        to_read: list[_ToRead] = []
        for (page, _, _), result in zip(
            pages, _in_threads(threads, lambda one: self._prepare(*one, check), pages), strict=True
        ):
            if isinstance(result, _ToRead):
                to_read.append(result)
            else:
                answers[page.url] = result
        return check, answers, to_read

    def _open(self, url: str) -> Candidate:
        page = self._websites.open(url)
        if isinstance(page, File):
            return Candidate(url, files=(page,))
        if is_taken_over(page.text):
            raise WebsiteError(f"{url} belongs to somebody else now")
        addresses = menu_files(page)
        files: list[File] = []
        is_incomplete = False
        for address in addresses:
            try:
                file = self._websites.open(address)
            except WebsiteError as error:
                log.warning("Can't download %s: %s", address, error)
                is_incomplete |= isinstance(error, SiteDown)
            else:
                if isinstance(file, File):
                    files.append(file)
        links = (*menu_links(page), *(link for link in food_links(page) if link not in addresses))
        return Candidate(url, page.text, tuple(files), links, is_incomplete)

    def _prepare(self, page: Candidate, page_hash: str, menu_id: UUID, check: MenuCheck) -> Answer | _ToRead:
        restaurant = check.restaurant
        if known := check.known_answer(page_hash, page.url):
            return known
        if self._restaurants.is_page_without_menu(page_hash, restaurant.city):
            return NotAMenu(page_hash)
        lately = self._clock() - TRUST_ADDRESS_FOR
        if copy := self._restaurants.find_copy(page_hash, page.url, not_of=restaurant.id, read_after=lately):
            menu = replace(copy.menu, id=menu_id, url=page.url, page_hash=page_hash)
            return check.answer(menu, copy.restaurant_name)
        pictures = as_pictures(page.files)
        if not page.text and not pictures:
            raise WebsiteError(f"Can't read a menu from {page.files[0].kind if page.files else 'an empty page'}")
        return _ToRead(page.url, page_hash, menu_id, page.text, pictures)

    def _ask_ai(self, page: _ToRead, check: MenuCheck) -> Answer:
        reading = self._reader.read_menu(page.text, page.pictures)
        dishes = reading.believed_dishes(None if page.pictures else page.text)
        if not dishes:
            return NotAMenu(page.page_hash)
        menu = Menu(page.menu_id, page.url, page.page_hash, dishes, language=reading.language_code)
        return check.answer(menu, reading.name_on_menu)

    @staticmethod
    def _explained(url: str, answer: Answer | Exception, check: MenuCheck) -> Answer:
        if not isinstance(answer, Exception):
            return answer
        log.warning("%s: can't read %s: %s", check.restaurant.name, url, answer)
        if isinstance(answer, WebsiteError):
            return PageUnreadable(_reason(answer, Reason.NO_MENU), str(answer))
        if isinstance(answer, AnswerTooLong):  # it will be tomorrow too
            return PageUnreadable(Reason.NO_MENU, "The menu is too long for the AI")
        return ReaderFailed(answer, is_ai_limit=isinstance(answer, AiLimitReached))


def _reason(error: WebsiteError, otherwise: Reason) -> Reason:
    if isinstance(error, NotAllowed):
        return Reason.BLOCKED
    return Reason.UNREACHABLE if isinstance(error, SiteDown) else otherwise


def _attempt[T, R](work: Callable[[T], R], item: T) -> R | Exception:
    try:
        return work(item)
    except Exception as error:  # the caller decides which pages can fail
        return error


def _in_threads[T, R](threads: ThreadPoolExecutor, work: Callable[[T], R], items: Sequence[T]) -> list[R | Exception]:
    return list(threads.map(partial(_attempt, work), items))
