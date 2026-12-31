import logging
from contextlib import suppress

from where_to_eat.adapters.websites import WebsiteError, Websites
from where_to_eat.domain.listing import Listing, likely_sites, own_site
from where_to_eat.domain.page import Page, contact_links, is_taken_over

log = logging.getLogger(__name__)


class FindWebsite:
    """Guesses the address from the name. It counts only if the website shows the phone of the restaurant."""

    def __init__(self, websites: Websites) -> None:
        self._websites = websites

    def __call__(self, listing: Listing) -> str | None:
        if not listing.phones:
            return None
        try:
            website = self._search(listing)
        except Exception:  # whatever it is, the import goes on
            log.exception(f"{listing.name}: the search for its website failed")
            return None
        if website:
            log.info(f"{listing.name}: found its website, {website}")
        return website

    def _search(self, listing: Listing) -> str | None:
        for url in likely_sites(listing.name, listing.city, listing.emails):
            home = self._open(url)
            if not home or not own_site([home.url]) or is_taken_over(home.text):
                continue
            contacts = (page for link in contact_links(home) if (page := self._open(link)))
            if any(listing.has_phone_in(page.text) for page in (home, *contacts)):
                return home.url
        return None

    def _open(self, url: str) -> Page | None:
        with suppress(WebsiteError):
            if isinstance(page := self._websites.open(url), Page):
                return page
        return None
