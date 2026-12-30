import pytest

from where_to_eat.domain.geography import Address, Coordinates
from where_to_eat.domain.listing import Listing, own_site, site_from_emails
from where_to_eat.domain.names import is_generic

BAR = "alcoholic_beverage_venue"


@pytest.mark.parametrize(
    ("name", "website", "kind", "town", "wanted"),
    [
        ("Small Bar", None, BAR, "Valencia", False),
        ("Bar with a site", "https://b.example/", BAR, "Valencia", True),
        ("Bar Pepe", None, "tapas_bar", "Valencia", True),
        ("Bodega Restaurante", None, "restaurant", "Valencia", True),
        ("Sportium", "https://b.example/", BAR, "Valencia", False),
        ("Rocafort Pizza", "https://b.example/", "restaurant", "Rocafort", False),
        ("Arrocería", None, "restaurant", "El Palmar", True),
        ("Horchatería", None, "restaurant", "València", True),
        ("No town", None, "restaurant", None, True),
        ("Paella Delivery", "https://b.example/", "food_delivery_service", "Valencia", True),
        ("Weddings", "https://b.example/", "caterer", "Valencia", False),
    ],
)
def test_places_we_want(name, website, kind, town, wanted):
    listing = Listing("o", name, "Valencia", Coordinates(39, 0), (kind,), Address(city=town), website)
    assert listing.is_wanted == wanted


def test_own_site():
    assert own_site(["", "https://facebook.com/k", "https://known.example/#menu"]) == "https://known.example/"
    assert own_site(["https://m.facebook.com/k", "ftp://a.example", "https://glovoapp.com/a"]) is None


@pytest.mark.parametrize(
    ("name", "emails", "site"),
    [
        ("Bar L'Hostalet", ["Info@BarHostalet.es "], "http://barhostalet.es/"),
        ("Café Mamá", ["x@gmail.com", "hola@elcafedemama.com"], "http://elcafedemama.com/"),
        ("Horno Rozalén", ["horno@gmx.es"], None),  # of a provider, not of the restaurant
        ("Bar Valencia", ["bar@hotelvalencia.example"], None),  # only says the city and the kind of place
        ("Rozalén", ["rozalen", "a@b@rozalen", "x@rozalen .es", "x@facebook.com"], None),
        ("Rozalén", [], None),
    ],
)
def test_site_from_emails(name, emails, site):
    assert site_from_emails(name, "Valencia", emails) == site


def test_names():
    assert is_generic("La Pizza") and not is_generic("Ma Khin")
