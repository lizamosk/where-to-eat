import { type SyntheticEvent, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { type City, findCity, VALENCIA } from "@/lib/cities";
import { allDishes, discover, type Query, withDistances } from "@/lib/discover";
import { canLocate, locate, LOCATION_ANSWER, mayLocate } from "@/lib/location";
import { readStored, type SavedSearch, saveSearch, writeStored } from "@/lib/storage";
import { useRecentSearches, useStored } from "./storage";

const LAST_CITY = "city";

type UnfinishedSearch = { query: Query; startedFrom: string | null } & (
  { step: "ask" | "loading" } | { step: "error"; error: string }
);

export function useSearch() {
  const savedId = useSearchParams().get("s");
  const recent = useRecentSearches();
  const [lastUnfinished, setLastUnfinished] = useState<UnfinishedSearch | null>(null);
  const [latest, setLatest] = useState<{ saved: SavedSearch; locationFailed: boolean }>();
  const latestRun = useRef(0);
  useEffect(() => () => void latestRun.current++, []); // after leaving, the answer is saved but does not open

  const isLatest = !!latest && latest.saved.id === savedId;
  // `latest` is for a browser that blocks storage
  const saved = recent?.find((search) => search.id === savedId) ?? (isLatest ? latest.saved : undefined);
  const unfinished = lastUnfinished?.startedFrom === savedId ? lastUnfinished : null; // Back and Forward leave it

  function submit(query: Query) {
    if (canLocate() && !readStored(LOCATION_ANSWER)) setLastUnfinished({ step: "ask", query, startedFrom: savedId });
    else runSearch(query);
  }

  function answerLocation(query: Query, answer: "yes" | "no") {
    writeStored(LOCATION_ANSWER, answer);
    runSearch(query, answer === "yes");
  }

  async function runSearch(query: Query, withLocation = mayLocate()) {
    const thisRun = ++latestRun.current;
    setLastUnfinished({ step: "loading", query, startedFrom: savedId });
    window.scrollTo(0, 0);
    try {
      const locating = withLocation ? locate() : null;
      const answer = await discover(query);
      const position = await locating;
      const saved = saveSearch(query, withDistances(answer, position), !!position);
      if (thisRun !== latestRun.current) return;
      setLastUnfinished(null);
      if (new URLSearchParams(window.location.search).get("s") !== savedId) return;
      setLatest({ saved, locationFailed: withLocation && !position });
      window.history.pushState(null, "", `/?s=${saved.id}`);
    } catch (error) {
      if (thisRun !== latestRun.current) return;
      setLastUnfinished({ step: "error", query, startedFrom: savedId, error: (error as Error).message });
    }
  }

  function goHome() {
    latestRun.current++;
    setLastUnfinished(null);
  }

  return {
    unfinished,
    saved: unfinished ? undefined : saved,
    query: unfinished?.query ?? saved,
    isHome: !savedId && !unfinished,
    isMissing: !unfinished && !saved && !!recent,
    isLatest,
    locationFailed: isLatest && latest.locationFailed,
    foundCount: isLatest ? allDishes(latest.saved.answer.places).length : 0,
    submit,
    answerLocation,
    runSearch,
    goHome,
  };
}

export function useSearchForm(cities: City[], query: Query | undefined, onSubmit: (query: Query) => void) {
  const lastCity = useStored(LAST_CITY);
  const [dish, setDish] = useState(query?.dish ?? "");
  const [pickedCity, setCity] = useState<City>();
  const defaultCity = findCity(cities, VALENCIA.name) ?? cities[0] ?? VALENCIA;
  const city = pickedCity ?? findCity(cities, query?.city) ?? findCity(cities, lastCity) ?? defaultCity;

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    if (!dish.trim()) return;
    writeStored(LAST_CITY, city.name);
    onSubmit({ dish: dish.trim(), city: city.name });
  }

  return { dish, setDish, city, setCity, submit };
}
