import { useState } from "react";
import { capitalize } from "@mui/material/utils";
import { allDishes, isBestMatch, type Position, servesSearchedDish, withDistances } from "@/lib/discover";
import { findPlaces, relaxFilters } from "@/lib/filters";
import { dishCount } from "@/lib/format";
import { locate, LOCATION_ANSWER } from "@/lib/location";
import { type SavedSearch, updateSearch, writeStored } from "@/lib/storage";
import text, { fill, plural } from "@/lib/text";
import { useFilters } from "./filters";

export function useDistances(saved: SavedSearch, failedBefore: boolean) {
  const [{ answer, located }, setView] = useState<Pick<SavedSearch, "answer" | "located">>(saved);
  const [locating, setLocating] = useState(false);
  const [locationFailed, setLocationFailed] = useState(failedBefore);

  function applyPosition(position: Position | null) {
    const view = { answer: withDistances(answer, position), located: !!position };
    setView(view);
    updateSearch(saved.id, view.answer, view.located);
  }

  async function toggleLocation() {
    if (locating) return;
    writeStored(LOCATION_ANSWER, located ? "no" : "yes");
    setLocationFailed(false);
    if (located) return applyPosition(null);
    setLocating(true);
    const position = await locate();
    setLocating(false);
    if (position) applyPosition(position);
    else setLocationFailed(true);
  }

  return { answer, located, locating, locationFailed, toggleLocation };
}

export function useResults({ answer, located, dish }: Pick<SavedSearch, "answer" | "located" | "dish">) {
  const [filters, changeFilters] = useFilters();
  const places = findPlaces(answer.places, filters);
  const total = allDishes(answer.places).length;
  const shown = allDishes(places).length;
  const hidden = total - shown;
  const allMatching = answer.places.filter(servesSearchedDish);
  const matchingCount = places.filter(servesSearchedDish).length;

  function title() {
    if (!shown) return plural(text.results.allHidden, total);
    if (matchingCount) return plural(text.results.title, matchingCount, { dish: capitalize(dish) });
    return fill(allMatching.length ? text.results.filteredOut : text.results.onlySimilar, { dish });
  }

  function status() {
    if (!total) return text.results.nothing;
    return fill(hidden ? text.results.shownAndHidden : text.results.shown, { dishes: dishCount(shown), hidden });
  }

  return {
    filters,
    changeFilters,
    relaxedFilters: relaxFilters(answer.places, filters),
    places,
    isEmpty: !total,
    allHidden: !shown,
    highlightBest: allMatching.some(({ dishes: [topDish] }) => !isBestMatch(topDish)),
    title: title(),
    status: status(),
    note: [located && text.results.sorted, hidden > 0 && fill(text.results.hidden, { dishes: dishCount(hidden) })]
      .filter(Boolean)
      .join(", "),
  };
}
