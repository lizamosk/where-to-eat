import pytest
from hypothesis import given
from hypothesis import strategies as st

from where_to_eat.domain.dish import Allergen, Diet, Money
from where_to_eat.domain.reading import ClaimedDish, Reading


def believed(*dishes, text=None):
    return Reading(tuple(dishes)).believed_dishes(text)


def test_messy_answer_is_cleaned():
    dishes = believed(
        ClaimedDish(" Soup\0 ", "", ("", " leek "), 5, "€"),
        ClaimedDish("Bread", "Pan", price=2),  # the currency of the others
        ClaimedDish("Fish", "Pescado", price=9, currency="euros"),
        ClaimedDish(" ", "x", price=1, currency="EUR"),
    )
    assert [(d.name, d.original_name, d.ingredients, d.price) for d in dishes] == [
        ("Soup", "Soup", ("leek",), Money(500, "EUR")),
        ("Bread", "Pan", (), Money(200, "EUR")),
        ("Fish", "Pescado", (), Money(900, "EUR")),
    ]
    assert believed(ClaimedDish("Soup", "Sopa", price=5))[0].price is None  # 5 of what?


def test_prices_become_cents():
    prices = [11.5, 9.99, 0.29, 0, None, float("nan"), 1e12, -1]
    dishes = believed(*(ClaimedDish("Soup", "Sopa", price=price, currency="EUR") for price in prices))
    assert [dish.price and dish.price.cents for dish in dishes] == [1150, 999, 29, 0, None, None, None, None]


def test_wrong_diet_is_dropped():
    cheese = ClaimedDish(
        "Cheese", "Queso", allergens=frozenset({Allergen.MILK}), diets=frozenset({Diet.VEGAN, Diet.GLUTEN_FREE})
    )
    assert believed(cheese)[0].diets == {Diet.GLUTEN_FREE}


def test_only_what_is_written():
    text = "Ensalada de pollo 11,50 €\nGyozas\nCarne de pollo\n5,50"
    dishes = believed(
        ClaimedDish("Salad", "Ensalada  de POLLO", price=11.5, currency="EUR"),
        ClaimedDish("Salad", "Ensalada de pollo", price=8, currency="EUR"),  # wrong price
        ClaimedDish("Invented", "Sopa inventada", price=5.5, currency="EUR"),
        ClaimedDish("Gyozas", "Gyozas: carne de pollo", price=5.5, currency="EUR"),
        ClaimedDish("Gyozas", "Gyozas: gambas", price=5.5, currency="EUR"),
        text=text,
    )
    assert [(d.original_name, d.price and d.price.cents) for d in dishes] == [
        ("Ensalada  de POLLO", 1150),
        ("Ensalada de pollo", None),
        ("Gyozas: carne de pollo", 550),
    ]


@pytest.mark.parametrize(
    ("price", "currency", "courses", "expected"),
    [(35, "EUR", 5, None), (16, "EUR", 5, 1600), (35, "EUR", 3, 3500), (155, "SEK", 5, 15500)],
)
def test_set_menu_price_on_courses(price, currency, courses, expected):
    """35 euros is for the whole menu, not for each course."""

    def claimed(name, price):
        return ClaimedDish(name, name, price=price, currency=currency)

    dishes = [claimed(f"Course {i}", price) for i in range(courses)]
    cents = {
        dish.name: dish.price and dish.price.cents
        for dish in believed(*dishes, claimed("Gourmet set menu", price), claimed("Flan", 6))
    }
    assert (cents["Course 0"], cents["Flan"], cents["Gourmet set menu"]) == (expected, 600, price * 100)


@pytest.mark.parametrize(("said", "code"), [("ES", "es"), (" ca ", "ca"), ("Spanish", None), (None, None), ("", None)])
def test_language(said, code):
    assert Reading((), language=said).language_code == code


text = st.none() | st.text(max_size=8)
claims = st.builds(
    ClaimedDish,
    name=st.text(max_size=8),
    original_name=st.text(max_size=8),
    ingredients=st.lists(st.text(max_size=4), max_size=3).map(tuple),
    price=st.none() | st.floats(),
    currency=st.sampled_from([None, "EUR", "€", "$", "usd", "euros"]),
    allergens=st.frozensets(st.sampled_from(Allergen)),
    diets=st.frozensets(st.sampled_from(Diet)),
)


@given(st.lists(claims, max_size=8), text)
def test_any_answer_gives_valid_dishes(dishes, text):
    """The constructors check them, so it is enough that nothing is raised."""
    assert len(believed(*dishes, text=text)) <= len(dishes)
