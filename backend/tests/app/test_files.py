import io

import pypdfium2
import pytest
from PIL import Image

from where_to_eat.adapters.ai import AiError
from where_to_eat.adapters.pictures import as_pictures, pdf_pages
from where_to_eat.domain.page import File


def as_file(kind, size=(1000, 1400), pages=1):
    out = io.BytesIO()
    page = Image.new("RGB", size)
    page.save(out, kind, **({"save_all": True, "append_images": [page] * (pages - 1)} if kind == "PDF" else {}))
    return out.getvalue()


@pytest.mark.parametrize(
    ("page", "sent"),
    [
        ("<iframe src='/files/food.pdf'></iframe>", 3),
        ("<p>Our menu</p><a href='/files/food.pdf'>Download</a>", 3),
        ("<img src='/a.jpg'>", 1),
        ("<img src='/icon.jpg'><img src='/logo.png'><img src='/a.jpg'>", 1),
        ("<img src='/tall.jpg'>", 3),
        ("<img src='/missing.jpg'><img src='/a.jpg'>", 1),
    ],
)
def test_menu_in_files(world, page, sent):
    world.web.pages = {
        "/": page,
        "/files/food.pdf": as_file("PDF", pages=3),
        "/a.jpg": as_file("JPEG"),
        "/icon.jpg": as_file("JPEG", (64, 64)),
        "/tall.jpg": as_file("JPEG", (1000, 5500)),
    }
    world.ai.read_menu = lambda _: [world.ai.dish("Not in the text", 9, currency="EUR")]  # we can't check pictures
    cafe = world.add()
    assert world.check(cafe) == "READ" and world.dishes(cafe) == ["Not in the text"]
    assert world.ai.menus[0].count(None) == sent
    assert world.check(cafe) == "UNCHANGED"
    for path in ("/files/food.pdf", "/a.jpg", "/tall.jpg"):
        world.web.pages[path] = as_file("JPEG", (900, 900))
    assert world.check(cafe) == "READ"


def test_file_of_a_page_is_read_once(world):
    """Its name says that it is about dishes, but it is not a link to follow too."""
    world.web.pages = {"/": "<p>Hola</p><a href='/platos.pdf'>Platos</a>", "/platos.pdf": as_file("PDF")}
    world.check(world.add())
    assert world.web.asked.count("/platos.pdf") == 1 and len(world.ai.menus) == 1


def test_broken_file(world):
    world.web.pages = {"/": b"%PDF-1.4 broken"}
    cafe = world.add()
    world.check(cafe)
    assert world.checked(cafe) == "no_menu" and not world.ai.menus


@pytest.mark.parametrize("size", [(200, 1700), (1700, 200), (595, 842), (10, 9000)])
def test_long_pdf_page(size):
    with pypdfium2.PdfDocument.new() as pdf:
        pdf.new_page(*size)
        out = io.BytesIO()
        pdf.save(out)
    [page] = pdf_pages(out.getvalue())
    assert max(page.size) <= 20_001
    assert bool(as_pictures([File("application/pdf", out.getvalue())])) == (size != (10, 9000))


@pytest.mark.parametrize("ink", [0, 60, 200, 255])
def test_text_on_transparent_picture(ink):
    menu = Image.new("LA", (600, 600), (ink, 0))
    menu.paste((ink, 255), (200, 200, 400, 400))
    out = io.BytesIO()
    menu.save(out, "PNG")
    [sent] = as_pictures([File("image/png", out.getvalue())])
    darkest, lightest = Image.open(io.BytesIO(sent)).convert("L").getextrema()
    assert lightest - darkest > 150


def too_long_above(world, size):
    """The AI's answer is too long for more than `size` lines and pictures together."""

    def read(parts):
        count = sum(len(part.splitlines()) if part else 1 for part in parts)
        return "too long" if count > size else world.ai.read_lines(parts)

    world.ai.read_menu = read


LINES = "".join(f"<p>Dish {letter} 1,00</p>" for letter in "abcdefgh")


def test_long_menu_is_read_in_parts(world):
    too_long_above(world, 2)
    world.web.pages = {"/": LINES}
    cafe = world.add()
    world.check(cafe)
    assert world.dishes(cafe) == [f"Dish {letter}" for letter in "abcdefgh"] and len(world.ai.menus) == 7


@pytest.mark.parametrize(
    ("files", "text", "asked"),
    [(3, True, [(1, 3), (1, 2), (0, 1)]), (1, True, [(1, 1), (1, 0), (0, 1)]), (2, False, [(0, 2), (0, 1), (0, 1)])],
)
def test_text_and_pictures_in_halves(world, files, text, asked):
    too_long_above(world, 3 if files == 3 else 1)
    pages = {f"/{i}.jpg": as_file("JPEG", (900, 900 + i)) for i in range(files)}
    world.web.pages = pages | {"/": "<p>Sopa 1,00</p>" * text + "".join(f"<img src='{path}'>" for path in pages)}
    world.check(world.add())
    assert [(sum(part is not None for part in parts), parts.count(None)) for parts in world.ai.menus] == asked


@pytest.mark.parametrize(
    ("page", "calls"),
    [("<p>One 1,00</p>", 1), (LINES, 3)],  # a half of a half is still too long: 4 parts at most
)
def test_long_menu_that_cannot_be_split(world, page, calls):
    too_long_above(world, 0)
    world.web.pages = {"/": page}
    cafe = world.add_with_menu("Cafe A", "Soup")
    with pytest.raises(AiError, match="too long"):
        world.check(cafe)
    assert world.checked(cafe) == "error" and world.dishes(cafe) == ["Soup"] and len(world.ai.menus) == calls
