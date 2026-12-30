import { memo, type ReactNode } from "react";
import type { Place } from "@/lib/discover";
import styles from "@/assets/styles/places.module.scss";

export type CardRowProps = { places: Place[]; columns: number; row: number; children: (place: Place) => ReactNode };

// Scrolling renders the list again, but not its rows
export default memo(function CardRow({ places, columns, row, children }: CardRowProps) {
  const start = row * columns;
  return (
    <div role="none" className={styles.cardRow}>
      {places.slice(start, start + columns).map((place, column) => (
        <div
          key={place.id}
          role="listitem"
          aria-posinset={start + column + 1}
          aria-setsize={places.length}
          className={styles.cardCell}
        >
          {children(place)}
        </div>
      ))}
    </div>
  );
});
