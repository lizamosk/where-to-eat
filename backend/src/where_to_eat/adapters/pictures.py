import io
import logging
import threading
from collections.abc import Iterator, Sequence
from itertools import islice

import pypdfium2
from PIL import Image, ImageStat

from where_to_eat.domain.page import File

log = logging.getLogger(__name__)
MAX_PICTURES = 20
MIN_SIDE = 500  # smaller ones are icons and banners
MAX_SIDE = 2000
pdf_lock = threading.Lock()  # the PDF library can't work in many threads


def as_pictures(files: Sequence[File]) -> list[bytes]:
    """Pages of PDFs and pictures as JPEG, without those we can't open."""
    return list(islice((picture for file in files for picture in _pictures(file)), MAX_PICTURES))


def _pictures(file: File) -> list[bytes]:
    try:
        return [part for image in _images(file) for part in _readable_parts(image)]
    except (OSError, ValueError, Image.DecompressionBombError, pypdfium2.PdfiumError) as error:
        log.warning("Can't open %s: %s", file.kind or "file", error)
        return []


def _images(file: File) -> Iterator[Image.Image]:
    if file.kind == "application/pdf":
        yield from pdf_pages(file.body)
    else:
        image = Image.open(io.BytesIO(file.body))
        yield _on_background(image.convert("RGBA")) if image.has_transparency_data else image.convert("RGB")


def _on_background(image: Image.Image) -> Image.Image:
    [brightness] = ImageStat.Stat(image.convert("L"), mask=image.getchannel("A")).mean
    background = Image.new("RGB", image.size, "white" if brightness < 128 else "black")
    background.paste(image, mask=image)
    return background


def pdf_pages(body: bytes) -> Iterator[Image.Image]:
    """One page at a time: all pages together need too much memory for a small server."""
    with pdf_lock, pypdfium2.PdfDocument(body) as pdf:
        for i in range(min(len(pdf), MAX_PICTURES)):
            short, long = sorted(pdf[i].get_size())
            # A long narrow page must stay readable, it is cut later. 20,000 is for memory
            scale = min(max(2000 / long, 1000 / short), 20_000 / long)
            yield pdf[i].render(scale=scale).to_pil()


def _readable_parts(image: Image.Image) -> Iterator[bytes]:
    """JPEGs. Very tall pictures are cut, or the text becomes too small."""
    width, height = image.size
    if min(width, height) < MIN_SIDE:
        return
    for top in range(0, height, 2 * width):
        part = image.crop((0, top, width, min(top + 2 * width, height)))
        part.thumbnail((MAX_SIDE, MAX_SIDE))
        out = io.BytesIO()
        part.convert("RGB").save(out, "JPEG", quality=85)
        yield out.getvalue()
