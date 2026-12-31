import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal, get_args
from urllib.parse import urlencode
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, StringConstraints

from where_to_eat.adapters.ai import AiError, AiLimitReached
from where_to_eat.adapters.postgres.database import migrate
from where_to_eat.application.discover import Discovery, UnknownCity
from where_to_eat.domain.dish import Allergen, Diet
from where_to_eat.domain.geography import Coordinates
from where_to_eat.domain.reading import clean
from where_to_eat.domain.search import FoundDish, NotADish, Place, PlaceWithDishes
from where_to_eat.entrypoints.application import Application
from where_to_eat.entrypoints.logs import start_logs
from where_to_eat.entrypoints.settings import Settings

MatchName = Literal["exact", "similar", "alternative", "near", "partial"]  # in the order of Match
type Name = Annotated[str, AfterValidator(clean), StringConstraints(min_length=1, max_length=100)]


class SearchRequest(BaseModel):
    city: Name
    dish: Name


class CityAnswer(BaseModel):
    name: str
    country: str


class DishAnswer(BaseModel):
    name: str
    name_original: str
    ingredients: list[str]
    price_cents: int | None
    currency: str | None
    allergens: list[Allergen] | None  # null: not checked
    diets: list[Diet] | None
    match: MatchName

    @classmethod
    def of(cls, found: FoundDish) -> DishAnswer:
        dish = found.dish
        return cls(
            name=dish.name,
            name_original=dish.original_name,
            ingredients=list(dish.ingredients),
            price_cents=dish.price.cents if dish.price else None,
            currency=dish.price.currency if dish.price else None,
            allergens=None if dish.allergens is None else [one for one in Allergen if one in dish.allergens],
            diets=None if dish.diets is None else [one for one in Diet if one in dish.diets],
            match=get_args(MatchName)[found.match],
        )


class MaybeAnswer(BaseModel):
    """Found by name, its menu was not read."""

    name: str
    address: str | None
    location: Coordinates
    maps_url: str

    @classmethod
    def of(cls, place: Place) -> MaybeAnswer:
        address = str(place.address or "") or None
        search = ", ".join(part for part in (place.name, address) if part)
        return cls(
            name=place.name,
            address=address,
            location=place.location,
            maps_url="https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": search}),
        )


class PlaceAnswer(MaybeAnswer):
    id: UUID
    menu_url: str
    dishes: list[DishAnswer]

    @classmethod
    def with_dishes(cls, found: PlaceWithDishes) -> PlaceAnswer:
        return cls(
            **dict(MaybeAnswer.of(found.place)),
            id=found.id,
            menu_url=found.menu_url,
            dishes=[DishAnswer.of(dish) for dish in found.dishes],
        )


class SearchResponse(BaseModel):
    places: list[PlaceAnswer]
    similar: list[str]
    maybe: list[MaybeAnswer]

    @classmethod
    def of(cls, found: Discovery) -> SearchResponse:
        return cls(
            places=[PlaceAnswer.with_dishes(place) for place in found.places],
            similar=list(found.similar),
            maybe=[MaybeAnswer.of(place) for place in found.maybe],
        )


def create_api(application: Application) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        application.close()

    api = FastAPI(title="Where to Eat", lifespan=lifespan)
    discover = application.discover

    @api.get("/health")
    def health() -> dict[str, str]:
        application.cities.find("Valencia")
        return {"status": "ok"}

    @api.get("/cities")
    def cities() -> list[CityAnswer]:
        return [CityAnswer(name=city.name, country=city.country) for city in application.cities.active()]

    @api.post("/discover")
    def search(wanted: SearchRequest) -> SearchResponse:
        return SearchResponse.of(discover(wanted.dish, wanted.city))

    def failure(status: int, message: str) -> JSONResponse:
        return JSONResponse({"error": message}, status)

    @api.exception_handler(RequestValidationError)
    def invalid(_: Request, _error: RequestValidationError) -> JSONResponse:
        return failure(400, "city and dish are required, up to 100 letters each")

    @api.exception_handler(UnknownCity)
    @api.exception_handler(NotADish)
    def refused(_: Request, error: Exception) -> JSONResponse:
        return failure(400, str(error))

    @api.exception_handler(AiLimitReached)
    def limit_reached(_: Request, error: AiLimitReached) -> JSONResponse:
        return failure(429, str(error))

    @api.exception_handler(AiError)
    def ai_failed(_: Request, error: AiError) -> JSONResponse:
        return failure(502, str(error))

    return api


def serve() -> FastAPI:
    start_logs()
    for server in (logging.getLogger("uvicorn"), logging.getLogger("uvicorn.access")):
        server.handlers.clear()
        server.propagate = True
    settings = Settings.read(os.environ)  # noqa: TID251
    migrate(settings.database_url)
    return create_api(Application(settings))
