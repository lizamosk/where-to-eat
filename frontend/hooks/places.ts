import { useCallback, useState } from "react";
import useMediaQuery from "@mui/material/useMediaQuery";
import type { Theme } from "@mui/material/styles";
import { useWindowVirtualizer } from "@tanstack/react-virtual";
import { isBestMatch, isSearchedDish, originalName, type Place } from "@/lib/discover";
import text, { fill, plural } from "@/lib/text";

export const useTwoColumns = () => useMediaQuery((theme: Theme) => theme.breakpoints.up("md"));

export function useOpenCards() {
  const [openCards, setOpenCards] = useState<string[]>([]);
  const toggleCard = (id: string) =>
    setOpenCards(openCards.includes(id) ? openCards.filter((other) => other !== id) : [...openCards, id]);
  return { openCards, toggleCard };
}

export function useVirtualRows(rowCount: number, estimatedHeight: number) {
  const [top, setTop] = useState(0);
  // Things above can change height (the other list, the search boxes): measure again
  const measureTop = useCallback((list: HTMLElement | null) => {
    if (!list) return;
    const observer = new ResizeObserver(() => setTop(Math.round(list.getBoundingClientRect().top + window.scrollY)));
    observer.observe(document.body); // also measures now
    observer.observe(list);
    return () => observer.disconnect();
  }, []);
  const virtualizer = useWindowVirtualizer({
    count: rowCount,
    estimateSize: () => estimatedHeight,
    overscan: 4,
    scrollMargin: top,
  });
  return { top, measureTop, virtualizer };
}

type CardOptions = { highlightBest: boolean; closedDishes: number; small: boolean; open: boolean };

export function usePlaceCard(place: Place, { highlightBest, closedDishes, small, open }: CardOptions) {
  const [topDish, ...otherDishes] = place.dishes;
  const hiddenDishes = otherDishes.slice(closedDishes - 1);

  function showMoreLabel() {
    if (!hiddenDishes.length) return small ? text.places.showIngredients : null;
    const message = small || hiddenDishes.some(isSearchedDish) ? text.places.more : text.places.moreSimilar;
    const more = plural(message, hiddenDishes.length);
    return fill(small ? text.places.showIngredientsAnd : text.places.show, { more });
  }

  return {
    topDish,
    original: originalName(topDish),
    highlighted: highlightBest && isBestMatch(topDish),
    shownDishes: open ? otherDishes : otherDishes.slice(0, closedDishes - 1),
    showMoreLabel: showMoreLabel(),
  };
}
