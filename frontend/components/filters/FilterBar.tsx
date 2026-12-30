import { useRef, useState } from "react";
import Typography from "@mui/material/Typography";
import { useFilterChoices } from "@/hooks/filters";
import type { Place } from "@/lib/discover";
import type { Filters } from "@/lib/filters";
import { formatPriceRange, joinWords } from "@/lib/format";
import text, { fill, fillNodes, plural } from "@/lib/text";
import TextButton from "../TextButton";
import ExcludePanel from "./ExcludePanel";
import FilterButton from "./FilterButton";
import PricePanel from "./PricePanel";
import styles from "@/assets/styles/filters.module.scss";

type Panel = "price" | "foods";
type Props = { places: Place[]; filters: Filters; onChange: (changed: Partial<Filters>) => void };

export default function FilterBar({ places, filters, onChange }: Props) {
  const { excluded, bestOnly, minCents, maxCents, includeUnpriced } = filters;
  const { priceSteps, currency, hasUnpriced, canBestOnly, unchecked } = useFilterChoices(places, excluded);
  const [openPanel, setOpenPanel] = useState<Panel>();
  const excludeButton = useRef<HTMLButtonElement>(null);
  const hasPriceLimit = minCents != null || maxCents != null;
  const noLimitLabel = includeUnpriced ? text.filters.price : text.filters.withPrice;
  const togglePanel = (panel: Panel) => setOpenPanel(openPanel === panel ? undefined : panel);

  return (
    <div className={styles.filterBar}>
      <div className={styles.filterButtons}>
        {priceSteps.length > 1 && (
          <FilterButton
            active={hasPriceLimit || !includeUnpriced}
            aria-expanded={openPanel === "price"}
            onClick={() => togglePanel("price")}
          >
            {hasPriceLimit ? formatPriceRange(filters, currency) : noLimitLabel}
          </FilterButton>
        )}
        {canBestOnly && (
          <FilterButton active={bestOnly} aria-pressed={bestOnly} onClick={() => onChange({ bestOnly: !bestOnly })}>
            {text.filters.best}
          </FilterButton>
        )}
        <FilterButton
          ref={excludeButton}
          active={excluded.length > 0}
          aria-expanded={openPanel === "foods"}
          onClick={() => togglePanel("foods")}
        >
          {excluded.length > 0 ? fill(text.filters.excludeCount, { count: excluded.length }) : text.filters.exclude}
        </FilterButton>
      </div>
      {openPanel === "price" && (
        <PricePanel
          steps={priceSteps}
          currency={currency}
          hasUnpriced={hasUnpriced}
          filters={filters}
          onChange={onChange}
        />
      )}
      {openPanel === "foods" && (
        <ExcludePanel
          excluded={excluded}
          onChange={(foods) => onChange({ excluded: foods })}
          onClose={() => {
            excludeButton.current?.focus();
            setOpenPanel(undefined);
          }}
        />
      )}
      {excluded.length > 0 && openPanel !== "foods" && (
        <Typography variant="body2" color="textSecondary" className={styles.hiding}>
          {fillNodes(text.filters.hiding, { foods: <b>{joinWords(excluded)}</b>, note: text.exclude.note })}{" "}
          <TextButton
            onClick={() => {
              excludeButton.current?.focus(); // this button goes away
              onChange({ excluded: [] });
            }}
          >
            {text.filters.stopHiding}
          </TextButton>
        </Typography>
      )}
      {unchecked > 0 && (
        <Typography variant="body2" className={styles.unchecked}>
          {plural(text.filters.unchecked, unchecked)}
        </Typography>
      )}
    </div>
  );
}
