import pytest

from where_to_eat.domain.geography import Address, Coordinates
from where_to_eat.domain.listing import Listing, is_worth_reading, own_site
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
    ],
)
def test_places_we_want(name, website, kind, town, wanted):
    listing = Listing("o", name, "Valencia", Coordinates(39, 0), (kind,), Address(city=town), website)
    assert listing.is_wanted == wanted


@pytest.mark.parametrize(
    ("name", "kind", "worth"),
    [
        ("Small Bar", BAR, False),
        ("Bar Restaurante Pepe", BAR, True),
        ("Paella Delivery", "food_delivery_service", False),
        ("Good Food", "restaurant", True),
    ],
)
def test_worth_reading(name, kind, worth):
    assert is_worth_reading(name, ["food_and_drink", kind]) == worth


def test_own_site():
    assert own_site(["", "https://facebook.com/k", "https://known.example/#menu"]) == "https://known.example/"
    assert own_site(["https://m.facebook.com/k", "ftp://a.example", "https://glovoapp.com/a"]) is None


def test_names():
    assert is_generic("La Pizza") and not is_generic("Ma Khin")
