import os
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from db import LimitReached, sql

SEARCH_URL = "https://mapstools.googleapis.com/v1:searchText"  # the search_places tool
PLACES_URL = "https://places.googleapis.com/v1/places"
MONTHLY_LOOKUPS = 1000  # free per month, then 2 cents each
MONTHLY_ADDRESSES = 10000  # free per month, then 0.5 cents each
http = httpx.Client(timeout=60)


def month() -> str:
    """Google starts a new month at midnight in California."""
    return datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m")


def google(method: str, url: str, fields: str = "", body: Any = None) -> dict[str, Any]:
    headers = {"X-Goog-Api-Key": os.environ["GOOGLE_MAPS_API_KEY"]}
    if fields:
        headers["X-Goog-FieldMask"] = fields  # fields decide the price
    response = http.request(method, url, json=body, headers=headers)
    response.raise_for_status()
    answer: dict[str, Any] = response.json()
    return answer


def search_places(question: str) -> dict[str, Any]:
    """Google returns a text summary and up to 10 places with coordinates."""
    return google("POST", SEARCH_URL, body={"textQuery": question, "pageSize": 10, "includeExtendedDetails": True})


def count(name: str, limit: int, what: str) -> None:
    counted = sql(
        "INSERT INTO usage (month, lookups) VALUES (%s, 1) ON CONFLICT (month) "
        "DO UPDATE SET lookups = usage.lookups + 1, updated_at = now() WHERE usage.lookups < %s RETURNING lookups",
        name,
        limit,
    )
    if not counted:
        raise LimitReached(f"{limit} free {what} are used this month")


def details(google_id: str) -> dict[str, Any]:
    """Website, rating and address. Google does not allow to save them."""
    count(month(), MONTHLY_LOOKUPS, "website lookups")
    return google("GET", f"{PLACES_URL}/{google_id}?languageCode=en", "websiteUri,rating,shortFormattedAddress")


def address(google_id: str) -> str | None:
    """Cheaper than details(), for places whose menu we already have. Google does not allow to save it."""
    count(f"{month()} address", MONTHLY_ADDRESSES, "address lookups")
    return google("GET", f"{PLACES_URL}/{google_id}?languageCode=en", "shortFormattedAddress").get(
        "shortFormattedAddress"
    )
