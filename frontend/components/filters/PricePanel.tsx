import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import Slider from "@mui/material/Slider";
import { usePriceSlider } from "@/hooks/filters";
import type { Filters, PriceStep } from "@/lib/filters";
import { formatPrice, formatPriceRange } from "@/lib/format";
import text from "@/lib/text";
import styles from "@/assets/styles/filters.module.scss";

type Props = {
  steps: PriceStep[];
  currency: string | null;
  hasUnpriced: boolean;
  filters: Filters;
  onChange: (changed: Partial<Filters>) => void;
};

export default function PricePanel({ steps, currency, hasUnpriced, filters, onChange }: Props) {
  const { range, thumbs, lastStep, grab, move, release } = usePriceSlider(steps, filters, onChange);
  return (
    <div className={styles.pricePanel}>
      <div className={styles.limit}>
        <span>{text.filters.priceLimit}</span>
        <span>{formatPriceRange(range, currency)}</span>
      </div>
      <div className={styles.slider}>
        <Slider
          getAriaLabel={(thumb) => (thumb === 0 ? text.filters.lowestPrice : text.filters.highestPrice)}
          getAriaValueText={(step, thumb) =>
            formatPrice(thumb === 0 ? steps[step].minCents : steps[step].maxCents, currency)
          }
          max={lastStep}
          value={thumbs}
          onPointerDown={(event) => event.button === 0 && grab()}
          onPointerCancel={() => release(thumbs)} // the phone took over the touch: Material UI does not report it
          onChange={(_, moved) => move(moved as number[])}
          onChangeCommitted={(_, moved) => release(moved as number[])}
        />
      </div>
      {hasUnpriced && (
        <FormControlLabel
          label={text.filters.includeUnpriced}
          className={styles.unpriced}
          control={
            <Checkbox
              checked={filters.includeUnpriced}
              onChange={(_, checked) => onChange({ includeUnpriced: checked })}
            />
          }
        />
      )}
    </div>
  );
}
