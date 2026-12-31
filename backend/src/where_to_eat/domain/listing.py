import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urldefrag, urlsplit

from where_to_eat.domain.geography import Address, Coordinates
from where_to_eat.domain.names import is_generic, long_words, spaced

IMPORT_AGAIN_AFTER = timedelta(days=1)
RETRY_IMPORT_AFTER = timedelta(hours=1)  # it failed, or its process has died
DELIVERY = "ubereats|glovoapp|just-eat|deliveroo"
# Not the restaurant's own site. Menus there are missing, closed for robots or old.
OTHER_SITES = re.compile(
    r"(^|\.)(facebook|instagram|tiktok|twitter|x|youtube|linktr|wa|whatsapp|tripadvisor|google|goo|thefork|eltenedor"
    rf"|{DELIVERY})\.[a-z.]+$"
)
BAR = "alcoholic_beverage_venue"  # all kinds of bars
CATERER = "caterer"
BETTING = re.compile(r"sportium|apuestas|codere|luckia", re.I)
# Some addresses in the city's border are of another town. These names are parts of the city
CITY_PARTS = {"Valencia": {"valencia", "el palmar", "poblados maritimos"}}


@dataclass(frozen=True, slots=True)
class Listing:
    """A restaurant as one source, such as Overture Maps, describes it. The same one can be in several sources."""

    id: str
    name: str
    city: str
    location: Coordinates
    kinds: tuple[str, ...]  # from general to specific, in the words of Overture: translate those of another source
    address: Address | None = None
    website: str | None = None
    is_corrected: bool = False  # the website is ours, the source has a wrong one

    @property
    def is_wanted(self) -> bool:
        """No bars and pubs without a website: mostly small ones, without a menu we could read. Tapas bars stay."""
        parts = CITY_PARTS.get(self.city)
        if parts and self.address and self.address.city and spaced(self.address.city).strip() not in parts:
            return False
        if CATERER in self.kinds or BETTING.search(f"{self.name} {self.website}"):
            return False
        return BAR not in self.kinds or self.website is not None


def own_site(urls: Sequence[str]) -> str | None:
    for url in urls:
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and parts.hostname and not OTHER_SITES.search(parts.hostname):
            return urldefrag(url.strip()).url
    return None


def site_from_emails(name: str, city: str, emails: Sequence[str]) -> str | None:
    """info@barhostalet.es of Bar L'Hostalet. Only if the domain has a word of the name, so never gmail.com."""
    own_words = {word for word in long_words(name) - long_words(city) if not is_generic(word)}
    domains = [email.rpartition("@")[2].strip().lower() for email in emails]
    own = [domain for domain in domains if any(word in domain for word in own_words)]
    return own_site([f"http://{domain}/" for domain in own if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", domain)])
