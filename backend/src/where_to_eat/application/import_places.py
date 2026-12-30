from collections import defaultdict
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from itertools import islice
from uuid import UUID, uuid7

from where_to_eat.adapters.postgres.cities import Cities
from where_to_eat.adapters.postgres.listings import Listings
from where_to_eat.adapters.postgres.restaurants import DuplicateRestaurant, Known, Restaurants, StaleRestaurant
from where_to_eat.domain.geography import City
from where_to_eat.domain.listing import IMPORT_AGAIN_AFTER, RETRY_IMPORT_AFTER, Listing
from where_to_eat.domain.restaurant import Deleted, Restaurant, after_import, refuse_mass_deletion

MAX_PLACES = 100_000  # all of them are in memory, about 1 KB each


class CityNotSupported(Exception):
    pass


class TooManyPlaces(Exception):
    pass


@dataclass(slots=True)
class Imported:
    new: int = 0
    merged: int = 0  # a source can have a restaurant twice
    known: int = 0
    new_website: int = 0
    deleted: int = 0


class ImportPlaces:
    def __init__(
        self, restaurants: Restaurants, listings: Listings, cities: Cities, clock: Callable[[], datetime]
    ) -> None:
        self._restaurants = restaurants
        self._listings = listings
        self._cities = cities
        self._clock = clock

    def start(self, source: str) -> bool:
        now = self._clock()
        return self._listings.start_import(source, now, next_at=now + RETRY_IMPORT_AFTER)

    def __call__(self, source: str, listings: Iterable[Listing]) -> Imported:
        listings = list(islice(listings, MAX_PLACES + 1))
        if len(listings) > MAX_PLACES:
            raise TooManyPlaces(f"{source} has more than {MAX_PLACES} places")
        cities = {name: self._city(name) for name in {listing.city for listing in listings}}
        # Of two duplicates always the same one decides about the website: ours, then the first ID
        wanted = sorted(
            (listing for listing in listings if listing.is_wanted),
            key=lambda listing: (not listing.is_corrected, listing.id),
        )
        known = self._listings.known(source)
        refuse_mass_deletion(
            before={ours.restaurant_id for ours in known.values()},
            after={known[listing.id].restaurant_id for listing in wanted if listing.id in known},
        )
        listings_of: defaultdict[UUID, list[Listing]] = defaultdict(list)
        decided: set[UUID] = set()
        result = Imported()
        for listing in wanted:
            if ours := known.get(listing.id):
                result.known += 1
            else:
                ours, is_new = self._add(listing, cities[listing.city])
                result.new += is_new
                result.merged += not is_new
            listings_of[ours.restaurant_id].append(listing)
            if (listing.website or listing.is_corrected) and ours.restaurant_id not in decided:
                decided.add(ours.restaurant_id)
                if listing.website != ours.website:
                    result.new_website += self._change_website(ours.restaurant_id, listing)
        self._listings.replace(source, listings_of)
        listed = self._listings.restaurants()
        for one in self._restaurants.summaries():
            status = after_import(one.status, is_listed=one.id in listed)
            if status != one.status:
                with suppress(StaleRestaurant):  # the next import does it
                    self._restaurants.save_status(one.id, one.status, status)
                    result.deleted += isinstance(status, Deleted)
        self._listings.finish_import(source, next_at=self._clock() + IMPORT_AGAIN_AFTER)
        return result

    def _city(self, name: str) -> City:
        if city := self._cities.find(name):
            return city
        raise CityNotSupported(f"{name} is not in the cities table")

    def _add(self, listing: Listing, city: City) -> tuple[Known, bool]:
        restaurant = Restaurant(
            id=uuid7(),
            name=listing.name,
            city=city,
            location=listing.location,
            address=listing.address,
            website=listing.website,
        )
        try:
            self._restaurants.add(restaurant)
        except DuplicateRestaurant:
            return self._restaurants.closest_with_name(listing.name, city, listing.location), False
        return Known(restaurant.id, restaurant.website), True

    def _change_website(self, restaurant_id: UUID, listing: Listing) -> bool:
        restaurant = self._restaurants.get(restaurant_id)
        change = restaurant.correct_website if listing.is_corrected else restaurant.change_website
        try:
            self._restaurants.save(change(listing.website), restaurant.status)
        except StaleRestaurant:
            return False
        return True
