import re
import unicodedata

GENERIC = re.compile(
    r"( (restaurant|restaurantes?|ristorante|trattoria|bar|cafe|cafeteria|coffee|pizzeria|pizza|bistrot?|tapas|taberna"
    r"|tasca|bodega|cerveceria|panaderia|pasteleria|heladeria|horchateria|hamburgueseria|burger|kebab|sushi|asador"
    r"|arroceria|grill|kitchen|cocina|comida|food|casa|menu|carta|home|inicio"
    r"|la|el|los|las|de|del|en|the|and|of|y|i))+ "
)


def spaced(text: str) -> str:
    """ "Açaí-Bar" -> " acai bar ", to find whole words."""
    text = "".join(c for c in unicodedata.normalize("NFKD", text).casefold() if not unicodedata.combining(c))
    return f" {' '.join(re.findall(r'[^\W_]+', text))} "


def letters(text: str) -> str:
    """ "San Tommàso" -> "santommaso". Like restaurants.name_key in Postgres."""
    return spaced(text).replace(" ", "")


def words(text: str) -> list[str]:
    """ "/Menú-Cortés_2.pdf" -> ["menu", "cortes", "pdf"]"""
    return re.findall(r"[a-z]+", spaced(text))


def long_words(text: str) -> set[str]:
    """Shorter ones, like "de" or "san", don't tell places apart."""
    return {word for word in words(text) if len(word) >= 4}


def is_generic(name: str) -> bool:
    """ "Restaurant" or "La Pizza": only says what kind of place it is."""
    return bool(GENERIC.fullmatch(spaced(name)))
