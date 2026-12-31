import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import urldefrag, urlsplit
from zlib import crc32

from where_to_eat.domain.geography import Address, Coordinates
from where_to_eat.domain.names import is_generic, letters, long_words, spaced

IMPORT_AGAIN_AFTER = timedelta(days=1)
RETRY_IMPORT_AFTER = timedelta(hours=1)  # it failed, or its process has died
SEARCH_AGAIN_AFTER = 30  # days
DELIVERY = "ubereats|glovoapp|just-eat|deliveroo"
# Not the restaurant's own site. Menus there are missing, closed for robots or old.
OTHER_SITES = re.compile(
    r"(^|\.)(facebook|instagram|tiktok|twitter|x|youtube|linktr|wa|whatsapp|tripadvisor|google|goo|thefork|eltenedor"
    rf"|{DELIVERY})\.[a-z.]+$"
)
KIND_WORDS = {"restaurante", "restaurant", "bar", "cafe", "cafeteria"}
SITE_BUILDERS = ("eatbu.com", "makro.rest", "makro.bar")
MAIL = re.compile(
    r"(gmail|googlemail|hotmail|outlook|live|msn|yahoo|ymail|icloud|me|telefonica|movistar|orange|ono|terra)\."
)
MIN_NAME = 4  # a shorter address is always of somebody else
BAR = "alcoholic_beverage_venue"  # all kinds of bars
CATERER = "caterer"
PHONE_DIGITS = 9  # shortcut: in Spain, make it depend on the country with the first city abroad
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
    wrong_website: str | None = None  # what the source has instead: of somebody else, or gone
    phones: tuple[str, ...] = ()
    emails: tuple[str, ...] = ()

    @property
    def is_wanted(self) -> bool:
        """No bars and pubs without a website: mostly small ones, without a menu we could read. Tapas bars stay."""
        parts = CITY_PARTS.get(self.city)
        if parts and self.address and self.address.city and spaced(self.address.city).strip() not in parts:
            return False
        if CATERER in self.kinds or BETTING.search(f"{self.name} {self.website}"):
            return False
        return BAR not in self.kinds or self.website is not None

    def is_day_to_search(self, today: date) -> bool:
        """For its website. Each has its own day, so a new town is not searched all at once."""
        return crc32(self.id.encode()) % SEARCH_AGAIN_AFTER == today.toordinal() % SEARCH_AGAIN_AFTER

    def has_phone_in(self, text: str) -> bool:
        """Without the country: +34 960 81 23 57 is also 960-812-357."""
        shown = re.sub(r"(?<=\d)[\s.\-()/]+(?=\d)", "", text)
        numbers = [re.sub(r"\D", "", phone)[-PHONE_DIGITS:] for phone in self.phones]
        return any(len(number) == PHONE_DIGITS and number in shown for number in numbers)


def likely_sites(name: str, city: str, emails: Sequence[str]) -> list[str]:
    """Bar Sol, Valencia -> barsol.es, restaurantesol.com, bar-sol.eatbu.com... Most of them don't exist."""
    whole = spaced(re.split(r"\||\(| - ", name)[0]).split()
    core = [word for word in whole if word not in KIND_WORDS and word not in spaced(city).split()]
    short = "".join(core)
    longer = [f"restaurante{short}", f"{short}restaurante", f"bar{short}", f"{short}{letters(city)}"]
    names = ["".join(whole), *([short, *longer] if core else [])]
    own = [f"{one}.{end}" for one in names for end in ("com", "es")]
    built = [
        f"{dash.join(words)}.{builder}" for words in (whole, core) for dash in ("-", "") for builder in SITE_BUILDERS
    ]
    hosts = [host for host in own + built if len(host.split(".")[0]) >= MIN_NAME]
    return [f"http://{host}/" for host in dict.fromkeys(_domains(emails) + hosts)]


def _domains(emails: Sequence[str]) -> list[str]:
    domains = [email.rpartition("@")[2].strip().lower() for email in emails]
    return [one for one in domains if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", one) and not MAIL.match(one)]


def own_site(urls: Sequence[str]) -> str | None:
    for url in urls:
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and parts.hostname and not OTHER_SITES.search(parts.hostname):
            return urldefrag(url.strip()).url
    return None


def site_from_emails(name: str, city: str, emails: Sequence[str]) -> str | None:
    """info@barhostalet.es of Bar L'Hostalet. Only if the domain has a word of the name, so never gmail.com."""
    own_words = {word for word in long_words(name) - long_words(city) if not is_generic(word)}
    return own_site([f"http://{domain}/" for domain in _domains(emails) if any(word in domain for word in own_words)])
