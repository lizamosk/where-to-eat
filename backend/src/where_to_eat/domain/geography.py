from dataclasses import dataclass
from uuid import UUID

from where_to_eat.domain.errors import DomainError


class InvalidCoordinates(DomainError):
    pass


@dataclass(frozen=True, slots=True)
class Coordinates:
    latitude: float
    longitude: float

    def __post_init__(self) -> None:
        if not -90 <= self.latitude <= 90:
            raise InvalidCoordinates(f"latitude {self.latitude}")
        if not -180 <= self.longitude <= 180:
            raise InvalidCoordinates(f"longitude {self.longitude}")


@dataclass(frozen=True, slots=True)
class Address:
    street: str | None = None
    postcode: str | None = None
    city: str | None = None
    country: str | None = None

    def __str__(self) -> str:
        return ", ".join(part for part in (self.street, self.city) if part)


@dataclass(frozen=True, slots=True)
class City:
    id: UUID
    name: str
    country: str  # ISO 3166: "ES"
