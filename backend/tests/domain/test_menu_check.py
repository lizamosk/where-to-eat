from dataclasses import replace

import pytest

from tests.domain.test_menu import BIG, menu_of
from tests.domain.test_restaurant import NEW, NOW
from where_to_eat.domain.branches import Branch
from where_to_eat.domain.dish import Money
from where_to_eat.domain.menu_check import MenuCheck, MenuFound, NotAMenu, Outcome, PageUnreadable, ReaderFailed
from where_to_eat.domain.page import Candidate
from where_to_eat.domain.restaurant import Reason, Running

URL, MORE = "https://a.example/carta", "https://a.example/postres"
TINY, WHOLE = menu_of("Tarta"), menu_of(*BIG)
START = MenuCheck.start(NEW, Branch("Cafe", "Valencia"))


def after_group(check, urls, answers):
    return check.learn(urls, answers).finish_group()


def test_check_is_over_with_enough_dishes():
    tiny = after_group(START, [URL], {URL: MenuFound(TINY)})
    assert not tiny.is_over and tiny.untried([URL, MORE, MORE]) == [URL, MORE]
    whole = after_group(tiny, [URL], {URL: MenuFound(WHOLE)})
    assert whole.is_over and whole.untried([MORE]) == [] and whole.outcome is Outcome.READ


@pytest.mark.parametrize(("menu", "further"), [(TINY, [MORE]), (WHOLE, [])])
def test_further_links_only_after_a_tiny_menu(menu, further):
    check, _ = START.with_pages([URL], [Candidate(URL, "text", links=(MORE,))])
    assert check.learn([URL], {URL: MenuFound(menu)}).further_links() == further


def test_same_text_at_two_addresses_is_asked_once():
    check, new = START.with_pages([URL, MORE], [Candidate(URL, "Menu"), Candidate(MORE, "Menu")])
    assert [page.url for page in new.values()] == [URL]
    assert check.with_pages([MORE], [Candidate(MORE, "Menu")])[1] == {}


def test_old_dishes_stay_for_an_unreadable_page_but_are_not_a_reading():
    old = replace(WHOLE, url=URL)
    check = MenuCheck.start(replace(NEW, menus=(old,), last_check=Running(NOW)), START.branch)
    learned = check.learn([URL], {URL: PageUnreadable(Reason.UNREACHABLE, "500")})
    assert learned.group.menus == (old,)
    unread = learned.finish_group()
    assert unread.found == () and unread.problems == {Reason.UNREACHABLE: "500"}
    assert unread.outcome is Outcome.NOTHING_READ and unread.finish().menus == (old,)
    both = after_group(check, [URL, MORE], {URL: PageUnreadable(Reason.NO_MENU, "404"), MORE: MenuFound(TINY)})
    assert both.found == (old, TINY)


@pytest.mark.parametrize("is_ai_limit", [True, False])
def test_ai_failure_after_a_tiny_menu(is_ai_limit):
    failure = ReaderFailed(RuntimeError(), is_ai_limit)
    check = after_group(START, [URL, MORE], {URL: MenuFound(TINY), MORE: failure})
    assert check.is_over and check.error is (failure.error if is_ai_limit else None)
    assert after_group(START, [URL], {URL: failure}).error is failure.error


def test_menu_in_foreign_money_is_not_a_menu():
    dollars = menu_of("Soup", more=[replace(TINY.dishes[0], price=Money(500, "USD"))])
    assert START.answer(dollars, "Cafe") == NotAMenu(dollars.page_hash)
    assert START.answer(TINY, "Cafe") == MenuFound(TINY, "Cafe")


def test_methods_return_a_new_check():
    after_group(START, [URL, MORE], {URL: MenuFound(TINY, "Cafe Sol"), MORE: NotAMenu("page")})
    START.with_problem(Reason.UNREACHABLE, "500")
    START.with_pages([URL], [Candidate(URL, "Menu")])
    assert MenuCheck.start(NEW, START.branch) == START
