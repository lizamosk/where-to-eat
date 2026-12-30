import csv
import sqlite3
from contextlib import closing
from pathlib import Path

from pydantic import BaseModel, Json

from where_to_eat.domain.geography import Address, Coordinates
from where_to_eat.domain.listing import Listing, own_site

SOURCE = "overture"
CORRECTIONS = Path(__file__).with_name("overture_corrections.csv")  # empty: Overture's is wrong, ours is not known
MAX_PLACES = 100_000  # all of them are in memory, about 1 KB each


class TooManyPlaces(Exception):
    pass


class PlaceRow(BaseModel):
    id: str
    name: str
    city: str
    address: Json[Address] | None
    lat: float
    lng: float
    websites: Json[list[str]]
    hierarchy: Json[list[str]]


def read_places(file: Path, corrections: Path = CORRECTIONS) -> list[Listing]:
    """Those that are not closed."""
    with corrections.open(encoding="utf-8", newline="") as lines:
        ours = {line["overture_id"]: line["website"] or None for line in csv.DictReader(lines)}
    with closing(sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True)) as conn:
        [count] = conn.execute("SELECT count(*) FROM places").fetchone()
        if count > MAX_PLACES:
            raise TooManyPlaces(f"{file} has {count} places, the limit is {MAX_PLACES}")
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, name, city, address, lat, lng, websites, hierarchy FROM places "
            "WHERE coalesce(status, '') NOT LIKE '%closed%'"
        ).fetchall()
    return [_place(PlaceRow.model_validate(dict(row)), ours) for row in rows]


def _place(row: PlaceRow, ours: dict[str, str | None]) -> Listing:
    return Listing(
        id=row.id,
        name=row.name,
        city=row.city,
        location=Coordinates(row.lat, row.lng),
        kinds=tuple(row.hierarchy),
        address=row.address,
        website=ours[row.id] if row.id in ours else own_site(row.websites),
        is_corrected=row.id in ours,
    )
