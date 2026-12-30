import httpx2
import pytest

from tests.fakes import FOOD
from where_to_eat.domain.dish import Allergen, Diet, Dish, Money
from where_to_eat.domain.search import DishQuery


def test_from_the_website_to_the_answer(world):
    world.import_places(("Cafe A", 39.4, ["https://a.example/"]), ("Soup House", 39.45))
    world.web.pages = {"/": FOOD}
    world.ai.search = {"groups": [["sopa", "soup"]], "main": "sopa", "similar": ["ramen"]}
    world.read_menus()
    answer = world.discover("  SOPA ", "valencia , es")
    [cafe] = answer["places"]
    address = "Overture street, Valencia"
    assert (cafe["name"], cafe["address"], cafe["menu_url"]) == ("Cafe A", address, "https://a.example/")
    assert cafe["location"] == {"latitude": 39.4, "longitude": -0.3}
    link = "https://www.google.com/maps/search/?api=1&query="
    assert cafe["maps_url"] == f"{link}Cafe+A%2C+Overture+street%2C+Valencia"
    assert cafe["dishes"] == [
        {
            "name": "Sopa",
            "name_original": "Sopa",
            "ingredients": [],
            "price_cents": 550,
            "currency": "EUR",
            "allergens": [],
            "diets": [],
            "match": "exact",
        }
    ]
    assert [place["name"] for place in answer["maybe"]] == ["Soup House"] and answer["similar"] == ["ramen"]
    world.discover("sopa")
    assert world.ai.searches == ["sopa"]


def test_restaurants_that_may_serve_it(world):
    for i, name in enumerate(("Açaí House", "The Acais", "Acaiteria", "Vegan Acai", "Bowl Place")):
        world.add(name, at=(39 + i, 0))
    world.add_with_menu("Acai Known", "Cake", at=(45, 0))
    world.add("Acai Roma", city="Rome")
    bowl = DishQuery((("acai",), ("bowl", "poke")), main="bowl")

    def names(query, limit=30):
        return [place.name for place in world.app.dishes.places_by_name(query, world.city(), limit)]

    assert names(bowl) == ["Açaí House", "The Acais", "Vegan Acai"]
    assert names(bowl, limit=1) == ["Açaí House"]
    assert names(DishQuery(bowl.groups, "bowl", diets=(("vegan",),))) == ["Vegan Acai"]


def test_not_checked_is_not_the_same_as_none(world):
    milk = frozenset({Allergen.SESAME, Allergen.MILK})
    world.add_with_menu("Cafe A", Dish("Soup", "Sopa"), Dish("Milk soup", "Sopa", allergens=milk, diets=frozenset()))
    dishes = {dish["name"]: dish for dish in world.discover()["places"][0]["dishes"]}
    assert (dishes["Soup"]["allergens"], dishes["Soup"]["diets"]) == (None, None)
    assert (dishes["Milk soup"]["allergens"], dishes["Milk soup"]["diets"]) == (["milk", "sesame"], [])


@pytest.mark.parametrize(
    "body",
    [
        {},
        [],
        {"city": "Valencia"},
        {"dish": "soup"},
        {"city": "Valencia", "dish": " "},
        {"city": "Valencia", "dish": "x" * 101},
        {"city": 5, "dish": "soup"},
        {"city": "Atlantis", "dish": "soup"},
        {"city": "\0", "dish": "soup"},
    ],
)
def test_bad_requests(world, body):
    response = world.api.post("/discover", json=body)
    assert response.status_code == 400 and response.json()["error"] and not world.ai.searches


@pytest.mark.parametrize(
    ("status", "message", "expected"),
    [
        (403, "Key limit exceeded (weekly limit). Manage it using https://openrouter.ai", 429),
        (402, "Insufficient credits", 429),
        (403, "This text is not allowed", 502),
        (400, "No", 502),
    ],
)
def test_errors_of_openrouter(world, status, message, expected):
    world.ai.search = httpx2.Response(status, json={"error": {"code": status, "message": message}})
    response = world.api.post("/discover", json={"city": "Valencia", "dish": "soup"})
    assert response.status_code == expected and response.json()["error"]


def test_not_a_dish(world):
    world.ai.search = {}
    response = world.api.post("/discover", json={"city": "Valencia", "dish": "abcde"})
    assert (response.status_code, response.json()) == (400, {"error": "This does not look like a dish"})


def test_cities(world):
    cities = world.api.get("/cities").json()
    assert {"name": "Valencia", "country": "ES"} in cities and len(cities) > 100
    assert world.city("malaga").name == "Malaga" and world.city("SAN SEBASTIAN, es") and not world.city("Atlantis")
    assert world.api.get("/health").json() == {"status": "ok"}


def matches(world, query, *dishes):
    """Name and match of each dish, as the index gives them."""
    if dishes:
        world.sql("TRUNCATE restaurants CASCADE")
        world.add_with_menu("Cafe A", *dishes)
    found = world.app.dishes.find_dishes(query, world.city())
    return [(one.dish.name, one.match.name) for place in found for one in place.dishes]


def words(*groups, main="", **more):
    return DishQuery(tuple(map(tuple, groups)), main, **more)


SALMON = Dish("Salmon pizza", "Pizza", ("mozzarella", "smoked salmon"))
BURGER = Dish("Hamburger", "Hamburguesa", ("beef",))


@pytest.mark.parametrize(
    ("query", "dish", "match"),
    [
        (words(["salmon"], ["pizza"]), SALMON, "EXACT"),
        (words(["fish", "salmon"], ["pizza"]), SALMON, "SIMILAR"),
        (words(["mozzarella"], ["pizza"]), SALMON, "SIMILAR"),  # not in the name
        (words(["ham"]), BURGER, None),
        (words(["anchovy"]), Dish("Anchovies", "x"), "EXACT"),
        (words(["anchovies"]), Dish("anchovy", "x"), "EXACT"),
        (words(["prawn"]), Dish("Large prawns", "x"), "EXACT"),
        (words(["tomato"]), Dish("Tomatoes", "x"), "EXACT"),
        (words(["jamon"]), Dish("Jamón ibérico", "x"), "EXACT"),
        (words(["jamón"]), Dish("Jamon", "x"), "EXACT"),
        (words(["creme brulee"]), Dish("Crème brûlée", "x"), "EXACT"),
        (words(["pancake"], main="pancake"), Dish("Brunch", "x", ("pancake syrup",)), None),
    ],
)
def test_matching(world, query, dish, match):
    assert matches(world, query, dish) == ([(dish.name, match)] if match else [])


@pytest.mark.parametrize("word", ["'", '"', "&", "|", "!", ":*", "a'); DROP TABLE dishes; --", "{x}", "%s", "the"])
def test_words_are_only_words(world, word):
    assert matches(world, words([word]), "Margherita pizza", "Soup") == []
    assert matches(world, words([word, "soup"])) == [("Soup", "SIMILAR")]
    assert matches(world, words(["soup"], diets=((word,),))) == []
    assert matches(world, words(["cake"], similar=(word, "-", "the"))) == []


def test_kinds_of_matches(world):
    fruit = words(["berry"], ["tiramisu"], main="tiramisu", wider=("fruit", "mango"))
    dishes = [Dish("Tiramisu", "x"), Dish("Mango cake", "x"), Dish("House tiramisu", "x", ("mangoes", "cream"))]
    assert matches(world, fruit, *dishes) == [("Tiramisu", "PARTIAL"), ("House tiramisu", "NEAR")]
    salmon = words(["salmon"], ["pancake"], main="pancake", similar=("salmon crepe", "salmon blini"))
    dishes = [
        Dish("Eggs Benedict brunch", "x", ("salmon", "pancake syrup")),  # not a pancake
        Dish("Crepe", "x", ("smoked salmon",)),
        Dish("Blueberry pancake", "x"),
        Dish("Salmon cake", "x"),
        Dish("Pancake", "x", ("salmon",)),
        Dish("Salmon pancake", "x"),
    ]
    assert matches(world, salmon, *dishes) == [
        ("Crepe", "ALTERNATIVE"),
        ("Blueberry pancake", "PARTIAL"),
        ("Pancake", "SIMILAR"),
        ("Salmon pancake", "EXACT"),
    ]


def test_diets(world):
    def burger(name, *diets):
        return Dish(name, "x", diets=frozenset(map(Diet, diets)))

    dishes = [
        burger("Falafel burger", "vegan"),
        burger("Cheese burger", "vegetarian", "gluten free"),
        burger("Vegan burger"),
        burger("Beef burger"),
        Dish("Old burger", "x"),
        Dish("Yogurt", "x", ("gluten-free granola",)),  # only the granola is
        Dish("Gluten-free bread", "x"),
    ]
    world.add_with_menu("Cafe A", *dishes)

    def names(*diets, groups=(("burger",),)):
        return {name for name, _ in matches(world, DishQuery(groups, diets=diets))}

    assert names(("vegan", "plant based")) == {"Falafel burger", "Vegan burger"}
    assert names(("vegetarian", "veggie", "vegan")) == {"Falafel burger", "Cheese burger", "Vegan burger"}
    assert names(("Gluten-free", "celiac")) == {"Cheese burger"}
    assert names(("vegan",), ("gluten free",)) == set()
    assert names(("gluten free",), groups=()) == {"Cheese burger", "Gluten-free bread"}


def test_cooking(world):
    world.ai.search = {"groups": [["chicken"]], "main": "chicken", "cooking": [["fried", "crispy"]]}
    world.add_with_menu("Cafe A", *(Dish(name, "x") for name in ("Fried chicken", "Crispy chicken", "Roast chicken")))
    world.add_with_menu("Cafe B", Dish("Chicken bites", "x", ("fried onion",)), at=(39.5, 0))

    def dishes():
        places = world.discover("fried chicken")["places"]
        return {dish["name"]: dish["match"] for place in places for dish in place["dishes"]}

    assert dishes() == {"Fried chicken": "exact", "Crispy chicken": "similar", "Chicken bites": "similar"}
    world.sql("DELETE FROM dishes WHERE name <> 'Roast chicken'")
    assert dishes() == {"Roast chicken": "partial"}


def test_cooking_is_not_a_restaurants_name(world):
    world.ai.search = {"groups": [["rice"]], "main": "rice", "cooking": [["fried"]]}
    world.add("Fried Fish House")
    world.add("Rice Corner", at=(39.5, 0))
    assert [place["name"] for place in world.discover("fried rice")["maybe"]] == ["Rice Corner"]


def test_only_this_city(world):
    world.add_with_menu("In Rome", "Soup", city="Rome", at=(41.9, 12.5))
    assert matches(world, words(["soup"])) == []


def test_prices(world):
    world.add_with_menu("Cafe A", Dish("Soup", "x", price=Money(999, "SEK")), Dish("Cold soup", "x"))
    dishes = {dish["name"]: (dish["price_cents"], dish["currency"]) for dish in world.discover()["places"][0]["dishes"]}
    assert dishes == {"Soup": (999, "SEK"), "Cold soup": (None, None)}
