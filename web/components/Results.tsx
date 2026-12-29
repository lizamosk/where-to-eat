"use client";
import { useCallback, useRef, useState } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import useMediaQuery from "@mui/material/useMediaQuery";
import type { Theme } from "@mui/material/styles";
import { visuallyHidden } from "@mui/utils";
import PlaceIcon from "@mui/icons-material/PlaceOutlined";
import { useWindowVirtualizer } from "@tanstack/react-virtual";
import {
  byDistance,
  dishCount,
  excludeRows,
  formatDistance,
  formatPrice,
  isReal,
  type Maybe,
  originalName,
  parseExcluded,
  type Position,
  type Query,
  type Row,
  toRows,
  withDistances,
} from "@/lib/discover";
import { canLocate, LOCATION, locate } from "@/lib/location";
import { formatDate, type Saved, store, update, useStored } from "@/lib/storage";
import Exclude, { TextButton } from "./Exclude";

const VIRTUAL_FROM = 11;
const EXCLUDED = "excluded"; // foods the user does not want, for every search
const MAYBE_SHOWN = 10;

type Props = {
  saved: Saved;
  fromHistory: boolean;
  noLocation: boolean;
  onSearch: (query: Query) => void;
};

export default function Results({ saved, fromHistory, noLocation, onSearch }: Props) {
  const { city, dish } = saved;
  const { answer, located, locating, noPosition, setLocation } = useDistances(saved, noLocation);
  const stored = useStored(EXCLUDED);
  const [unsaved, setUnsaved] = useState<string[]>(); // only if the browser blocks storage
  const excluded = unsaved ?? parseExcluded(stored);

  const rows = toRows(answer, located);
  const { shown, unchecked } = excludeRows(rows, excluded);
  const hidden = rows.length - shown.length;
  const real = shown.filter(isReal);
  const similar = shown.filter((row) => !isReal(row));

  return (
    <>
      {fromHistory && (
        <Typography variant="body2" color="textSecondary">
          Saved {formatDate(saved.at)}. <TextButton onClick={() => onSearch({ dish, city })}>Search again</TextButton>
        </Typography>
      )}
      <Box role="status" sx={visuallyHidden}>
        {rows.length ? `${dishCount(shown.length)} shown${hidden > 0 ? `, ${hidden} hidden` : ""}` : "No dishes found"}
      </Box>
      {rows.length > 0 ? (
        <>
          <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: 2, color: "text.secondary" }}>
            <Typography component="h1">
              <Box component="b" sx={{ color: "text.primary" }}>
                {rows.some(isReal) ? dishCount(real.length) : "No exact match"}
              </Box>{" "}
              in {city}
              {located && ", closest first"}
              {hidden > 0 && `, ${hidden} hidden`}
            </Typography>
            {canLocate() && (
              <TextButton onClick={() => setLocation(!located)}>
                {locating ? "Finding you…" : located ? "Stop using my location" : "Show closest first"}
              </TextButton>
            )}
          </Box>
          {noPosition && (
            <Typography variant="body2" sx={{ mt: 0.5 }}>
              We could not get your location, so the dishes are not sorted by distance.
            </Typography>
          )}
          <Exclude
            excluded={excluded}
            total={rows.length}
            hidden={hidden}
            unchecked={unchecked}
            onChange={(next) => setUnsaved(store(EXCLUDED, JSON.stringify(next)) ? undefined : next)}
          />
          {real.length > 0 && <DishList rows={real} located={located} />}
          {similar.length > 0 && (
            <>
              <Typography variant="h2" component="h2" sx={{ mt: 3 }}>
                Similar dishes
              </Typography>
              <DishList rows={similar} located={located} heading="h3" />
            </>
          )}
        </>
      ) : (
        <NothingFound saved={saved} onSearch={onSearch} />
      )}
      {answer.maybe.length > 0 && <MaybeList places={located ? byDistance(answer.maybe) : answer.maybe} located={located} />}
    </>
  );
}

/** The saved answer, with or without distances. */
function useDistances(saved: Saved, noLocation: boolean) {
  const [{ answer, located }, setView] = useState<Pick<Saved, "answer" | "located">>(saved);
  const [locating, setLocating] = useState(false);
  const [noPosition, setNoPosition] = useState(noLocation);

  function measure(position: Position | null) {
    const view = { answer: withDistances(answer, position), located: !!position };
    setView(view);
    update(saved.id, view.answer, view.located);
  }

  async function setLocation(on: boolean) {
    if (locating) return;
    store(LOCATION, on ? "yes" : "no");
    setNoPosition(false);
    if (!on) return measure(null);
    setLocating(true);
    const position = await locate();
    setLocating(false);
    if (position) measure(position);
    else setNoPosition(true);
  }

  return { answer, located, locating, noPosition, setLocation };
}

function MaybeList({ places, located }: { places: Maybe[]; located: boolean }) {
  const [all, setAll] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  return (
    <Box component="section" sx={{ pt: 3, maxWidth: 720 }}>
      <Typography variant="h2" component="h2">
        May serve it
      </Typography>
      <Typography variant="body2" color="textSecondary">
        Found by name. We have not read their menus.
      </Typography>
      <Box component="ul" ref={list} sx={{ listStyle: "none", m: 0, mt: 0.75, p: 0 }}>
        {places.slice(0, all ? places.length : MAYBE_SHOWN).map((place, index) => (
          <Box component="li" key={index} sx={{ pt: 1.25, borderBottom: 1, borderColor: "divider", overflowWrap: "anywhere" }}>
            <Box sx={{ display: "flex", justifyContent: "space-between", gap: 1.5, fontWeight: 700 }}>
              {place.name}
              {located && <Distance metres={place.distance_m} />}
            </Box>
            <Link href={place.maps_url} target="_blank" rel="noopener" variant="body2" sx={{ display: "flex", alignItems: "flex-start", minHeight: 44, pt: 0.25 }}>
              {place.address ?? "Open in Google Maps"}
            </Link>
          </Box>
        ))}
      </Box>
      {!all && places.length > MAYBE_SHOWN && (
        <TextButton
          onClick={() => {
            list.current?.querySelectorAll("a")[MAYBE_SHOWN - 1]?.focus(); // the button goes away
            setAll(true);
          }}
        >
          Show all
        </TextButton>
      )}
    </Box>
  );
}

function Distance({ metres }: { metres?: number }) {
  if (metres == null) return null;
  return (
    <Box component="span" sx={{ color: "primary.main", whiteSpace: "nowrap" }}>
      {formatDistance(metres)}
    </Box>
  );
}

function NothingFound({ saved: { dish, city, answer }, onSearch }: { saved: Saved; onSearch: Props["onSearch"] }) {
  return (
    <Box sx={{ maxWidth: 560 }}>
      <Typography variant="h2" component="h1" sx={{ mt: 1, overflowWrap: "anywhere" }}>
        No {dish} on the menus we have read
      </Typography>
      <Typography color="textSecondary" sx={{ my: 1 }}>
        Try a simpler name for the dish, or another city.
      </Typography>
      {answer.similar.length > 0 && (
        <>
          <Typography component="h2" sx={{ fontWeight: 700 }}>
            Try a similar dish
          </Typography>
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, my: 1.5 }}>
            {answer.similar.map((name) => (
              <Button key={name} variant="outlined" onClick={() => onSearch({ dish: name, city })}>
                {name}
              </Button>
            ))}
          </Box>
        </>
      )}
    </Box>
  );
}

type ListProps = { rows: Row[]; located: boolean; heading?: "h2" | "h3" };

function DishList({ rows, ...item }: ListProps) {
  const columns = useMediaQuery((theme: Theme) => theme.breakpoints.up("md")) ? 2 : 1;
  const sx = { display: "grid", gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`, columnGap: 7 };
  if (rows.length >= VIRTUAL_FROM) return <VirtualList rows={rows} {...item} columns={columns} sx={sx} />;
  return (
    <Box role="list" sx={sx}>
      {rows.map((row, index) => (
        <DishItem key={index} row={row} {...item} index={index} count={rows.length} />
      ))}
    </Box>
  );
}

function VirtualList({ rows, columns, sx, ...item }: ListProps & { columns: number; sx: object }) {
  const [top, setTop] = useState(0);
  // Things above can change height (the other list, the search boxes): measure again
  const measureTop = useCallback((node: HTMLElement | null) => {
    if (!node) return;
    const observer = new ResizeObserver(() => setTop(Math.round(node.getBoundingClientRect().top + window.scrollY)));
    observer.observe(document.body); // also measures now
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const virtualizer = useWindowVirtualizer({
    count: Math.ceil(rows.length / columns),
    estimateSize: () => 132,
    overscan: 4,
    scrollMargin: top,
  });
  return (
    <Box
      role="list"
      ref={measureTop}
      sx={{ position: "relative" }}
      style={{ height: virtualizer.getTotalSize() }}
    >
      {virtualizer.getVirtualItems().map((line) => (
        <Box
          key={line.key}
          role="none"
          data-index={line.index}
          ref={virtualizer.measureElement}
          sx={{ ...sx, position: "absolute", top: 0, left: 0, width: "100%" }}
          style={{ transform: `translateY(${line.start - top}px)` }}
        >
          {rows.slice(line.index * columns, (line.index + 1) * columns).map((row, column) => (
            <DishItem key={column} row={row} {...item} index={line.index * columns + column} count={rows.length} />
          ))}
        </Box>
      ))}
    </Box>
  );
}

type ItemProps = Omit<ListProps, "rows"> & { row: Row; index: number; count: number };

function DishItem({ row: { dish, place }, located, heading = "h2", index, count }: ItemProps) {
  const ingredients = dish.ingredients.join(", ");
  const original = originalName(dish);
  return (
    <Box
      role="listitem"
      aria-posinset={index + 1}
      aria-setsize={count}
      sx={{ display: "grid", gridTemplateColumns: "78px minmax(0, 1fr)", gap: 1.75, py: 1.75, borderBottom: 1, borderColor: "divider", overflowWrap: "anywhere" }}
    >
      <Price dish={dish} />
      <div>
        <Typography variant="h3" component={heading}>
          {dish.name}
        </Typography>
        {original && (
          <Typography variant="body2" sx={{ mt: 0.25 }}>
            {original}
          </Typography>
        )}
        <Typography variant="body2" color="textSecondary" sx={{ mt: 0.25, mb: 0.75 }}>
          {ingredients ? ingredients[0].toUpperCase() + ingredients.slice(1) : "Ingredients are not on the menu"}
        </Typography>
        <Box sx={{ display: "flex", justifyContent: "space-between", gap: 1.5, fontWeight: 700 }}>
          {place.name}
          {located && <Distance metres={place.distance_m} />}
        </Box>
        <Box sx={{ display: "flex", gap: 0.5, ml: -0.25 }}>
          <PlaceIcon sx={{ fontSize: 22 }} />
          <Link href={place.maps_url} target="_blank" rel="noopener" variant="body2" sx={{ lineHeight: "24px" }}>
            {place.address ?? "Open in Google Maps"}
          </Link>
        </Box>
        {dish.match === "partial" && (
          <Typography variant="body2" color="textSecondary">
            Partial match
          </Typography>
        )}
      </div>
    </Box>
  );
}

function Price({ dish }: { dish: Row["dish"] }) {
  const base = { width: 78, height: 78, display: "grid", placeItems: "center", textAlign: "center" };
  if (dish.price_cents == null)
    return (
      <Box sx={{ ...base, border: "2px dashed", borderColor: "text.secondary", borderRadius: "50%", color: "text.secondary", fontSize: 14, fontWeight: 700, lineHeight: 1.05 }}>
        No
        <br />
        price
      </Box>
    );
  const text = formatPrice(dish.price_cents, dish.currency);
  return (
    <Box sx={{ ...base, background: "url(/price-pan.svg) center / contain no-repeat", fontFamily: "var(--font-display)", fontSize: text.length > 7 ? 11 : text.length > 5 ? 14 : 16, whiteSpace: "nowrap" }}>
      {text}
    </Box>
  );
}
