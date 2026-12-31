from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, datetime
from itertools import islice
from uuid import UUID, uuid7

from where_to_eat.adapters.postgres.cities import Cities
from where_to_eat.adapters.postgres.listings import Listings
from where_to_eat.adapters.postgres.restaurants import DuplicateRestaurant, Known, Restaurants, StaleRestaurant
from where_to_eat.application.find_website import FindWebsite
from where_to_eat.domain.geography import City
from where_to_eat.domain.listing import Listing
from where_to_eat.domain.restaurant import Restaurant, State, refuse_mass_deletion, state_after_import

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
        self,
        restaurants: Restaurants,
        listings: Listings,
        cities: Cities,
        find_website: FindWebsite,
        clock: Callable[[], datetime],
        workers: int,
    ) -> None:
        self._restaurants = restaurants
        self._listings = listings
        self._cities = cities
        self._find_website = find_website
        self._clock = clock
        self._workers = workers

    def __call__(self, source: str, listings: Iterable[Listing]) -> Imported:
        listings = list(islice(listings, MAX_PLACES + 1))
        if len(listings) > MAX_PLACES:
            raise TooManyPlaces(f"{source} has more than {MAX_PLACES} places")
        cities = {name: self._city(name) for name in {listing.city for listing in listings}}
        known = self._listings.known(source)
        wanted = self._wanted(listings, known)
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
            if (listing.website or listing.wrong_website) and ours.restaurant_id not in decided:
                decided.add(ours.restaurant_id)
                if listing.website != ours.website:
                    result.new_website += self._change_website(ours.restaurant_id, listing)
        self._listings.replace(source, listings_of)
        listed = self._listings.restaurants()
        for one in self._restaurants.summaries():
            state = state_after_import(is_listed=one.id in listed)
            if state is not one.state:
                self._restaurants.save_state(one.id, state)
                result.deleted += state is State.DELETED
        self._cities.update_states()
        return result

    def _city(self, name: str) -> City:
        if city := self._cities.find(name):
            return city
        raise CityNotSupported(f"{name} is not in the cities table")

    def _wanted(self, listings: Iterable[Listing], known: Mapping[str, Known]) -> list[Listing]:
        """Of two duplicates the first one decides about the website: a corrected one, one that has it, the first ID."""
        in_order = sorted(listings, key=lambda one: (one.wrong_website is None, one.website is None, one.id))
        today = self._clock().date()
        with ThreadPoolExecutor(self._workers, "website") as pool:
            complete = pool.map(lambda listing: self._with_website(listing, known.get(listing.id), today), in_order)
            return [listing for listing in complete if listing.is_wanted]

    def _with_website(self, listing: Listing, ours: Known | None, today: date) -> Listing:
        """If the source has none: the one that we know, or can find."""
        if listing.website:
            return listing
        if ours and ours.website and ours.website != listing.wrong_website:
            return replace(listing, website=ours.website)
        if not listing.is_day_to_search(today):
            return listing
        return replace(listing, website=self._find_website(listing))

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
        is_wrong = restaurant.website and restaurant.website == listing.wrong_website
        change = restaurant.correct_website if is_wrong else restaurant.change_website
        try:
            self._restaurants.save(change(listing.website))
        except StaleRestaurant:
            return False
        return True
