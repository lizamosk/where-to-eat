import { useState } from "react";
import { debounce } from "@mui/material/utils";
import { allDishes, isBestMatch, type Place } from "@/lib/discover";
import {
  type Filters,
  NO_FILTERS,
  parseExcluded,
  type PriceRange,
  type PriceStep,
  priceSteps,
  uncheckedCount,
} from "@/lib/filters";
import { writeStored } from "@/lib/storage";
import { useStored } from "./storage";

const EXCLUDED_FOODS = "excluded";
const SLIDER_DELAY_MS = 300;

/** Excluded foods are for every search, the other filters only for this one. */
export function useFilters() {
  const [filters, setFilters] = useState(NO_FILTERS);
  const [storageBlocked, setStorageBlocked] = useState(false);
  const stored = useStored(EXCLUDED_FOODS);
  const excluded = storageBlocked ? filters.excluded : parseExcluded(stored);

  function changeFilters(changed: Partial<Filters>) {
    setFilters((current) => ({ ...current, ...changed }));
    if (changed.excluded) setStorageBlocked(!writeStored(EXCLUDED_FOODS, JSON.stringify(changed.excluded)));
  }

  return [{ ...filters, excluded }, changeFilters] as const;
}

export function useFilterChoices(places: Place[], excluded: string[]) {
  const dishes = allDishes(places);
  const bestCount = dishes.filter(isBestMatch).length;
  const currency = dishes.find((dish) => dish.currency)?.currency ?? null;
  return {
    priceSteps: priceSteps(places),
    currency,
    hasUnpriced: dishes.some((dish) => dish.price_cents == null),
    canBestOnly: bestCount > 0 && bestCount < dishes.length,
    unchecked: uncheckedCount(places, excluded),
  };
}

/** The slider moves at once. The places are filtered after the user lets go of it. */
export function usePriceSlider(steps: PriceStep[], filters: Filters, onChange: (range: PriceRange) => void) {
  const [moving, setMoving] = useState<PriceRange | null>(null);
  const [filterLater] = useState(() =>
    debounce((range: PriceRange) => {
      onChange(range);
      setMoving(null);
    }, SLIDER_DELAY_MS),
  );
  const { minCents, maxCents } = moving ?? filters;
  const lastStep = steps.length - 1;

  // At its end, a thumb hides nothing
  const rangeOf = ([low, high]: number[]) => ({
    minCents: low === 0 ? null : steps[low].minCents,
    maxCents: high === lastStep ? null : steps[high].maxCents,
  });

  return {
    range: { minCents, maxCents },
    thumbs: [
      minCents == null ? 0 : steps.findIndex((step) => step.minCents === minCents),
      maxCents == null ? lastStep : steps.findIndex((step) => step.maxCents === maxCents),
    ],
    lastStep,
    grab: () => filterLater.clear(),
    move: (thumbs: number[]) => setMoving(rangeOf(thumbs)),
    release: (thumbs: number[]) => filterLater(rangeOf(thumbs)),
  };
}
