"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import Image from "next/image";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import useMediaQuery from "@mui/material/useMediaQuery";
import type { Theme } from "@mui/material/styles";
import { visuallyHidden } from "@mui/utils";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import PlaceIcon from "@mui/icons-material/PlaceOutlined";
import { useWindowVirtualizer } from "@tanstack/react-virtual";
import {
  addNew,
  type Answer,
  byDistance,
  dishCount,
  excludeRows,
  formatDistance,
  formatPrice,
  isReal,
  type Maybe,
  newRows,
  originalName,
  parseExcluded,
  type Query,
  type Row,
  SERVICE_ERROR,
  toRows,
  withAddresses,
  withDistances,
  withoutDistances,
} from "@/lib/discover";
import { canLocate, forgetPosition, lastPosition, LOCATION, locate, mayLocate } from "@/lib/location";
import { EVERY, poll } from "@/lib/poll";
import { formatDate, type Saved, store, update, useStored } from "@/lib/storage";
import { DARK, RICE } from "@/lib/theme";
import Exclude, { TextButton } from "./Exclude";

const VIRTUAL_FROM = 11;
const EXCLUDED = "excluded"; // foods the user does not want, for every search
const MAYBE_SHOWN = 10;
const STOPPED = "The search stopped. Please search again.";
const LOST = "We lost the connection to the search.";

type Props = {
  saved: Saved;
  fromHistory: boolean;
  noLocation: boolean;
  onSearch: (query: Query) => void;
};

export default function Results({ saved, fromHistory, noLocation, onSearch }: Props) {
  const { city, dish } = saved;
  const { answer, lost, located, here, locating, noPosition, setLocation } = useLive(saved, fromHistory, noLocation);
  const stored = useStored(EXCLUDED);
  const [unsaved, setUnsaved] = useState<string[]>(); // only if the browser blocks storage
  const excluded = unsaved ?? parseExcluded(stored);
  const [shown, setShown] = useState(answer); // what is on the page
  const [added, setAdded] = useState(0);
  const count = useRef<HTMLHeadingElement>(null);

  // The list never moves while the user reads: after the first real match, new dishes wait for a tap
  const frozen = excludeRows(toRows(shown, false), excluded).shown.some(isReal);
  if (!frozen && shown !== answer) setShown(answer);
  const held = excludeRows(newRows(shown, answer), excluded).shown.length;

  const page = withDistances(withAddresses(shown, answer), here);
  const rows = toRows(page, located);
  const { shown: visible, unchecked } = excludeRows(rows, excluded);
  const hidden = rows.length - visible.length;
  const real = visible.filter(isReal);
  const similar = visible.filter((row) => !isReal(row));
  const searching = answer.state === "searching" && !lost;
  const problem = lost ? LOST : answer.state === "failed" ? (answer.error ?? SERVICE_ERROR) : null;
  const noMenu = answer.places.filter((place) => !place.menu && !place.error);
  const failed = answer.places.filter((place) => place.error);
  const locationButton = canLocate() && (located || [...answer.places, ...(answer.maybe ?? [])].some((place) => place.location));
  const again = () => onSearch({ dish, city });

  function showNew() {
    setShown(addNew(shown, answer));
    setAdded(held);
    count.current?.focus(); // the button goes away
  }

  /** For screen readers. */
  function statusText() {
    if (held > 0) return `${dishCount(held, "new ")} found`;
    if (!rows.length) return searching ? "" : (problem ?? "Search finished. No dishes found");
    const news = added ? `${added} new added. ` : "";
    const without = hidden > 0 ? `, ${hidden} hidden` : "";
    return `${news}${dishCount(visible.length)} shown${without}${searching ? ", still looking" : ""}`;
  }

  return (
    // The sticky button must not cover what gets the keyboard focus
    <Box sx={{ "& a, & button, & input": { scrollMarginTop: 72 } }}>
      {fromHistory && (
        <Typography variant="body2" color="textSecondary">
          Saved {formatDate(saved.at)}. <TextButton onClick={again}>Search again</TextButton>
        </Typography>
      )}
      <Box role="status" sx={visuallyHidden}>
        {statusText()}
      </Box>
      {rows.length > 0 ? (
        <>
          <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: 2, color: "text.secondary" }}>
            <Typography component="h1" ref={count} tabIndex={-1}>
              <Box component="b" sx={{ color: "text.primary" }}>
                {rows.some(isReal) ? dishCount(real.length) : `No exact match${searching ? " yet" : ""}`}
              </Box>{" "}
              in {city}
              {located && ", closest first"}
              {hidden > 0 && `, ${hidden} hidden`}
            </Typography>
            {locationButton && (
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
          {searching && <StillLooking answer={answer} />}
          {answer.state === "done" && answer.total == null && (
            <Typography sx={{ my: 1 }}>
              These are from menus we have already read. <TextButton onClick={() => onSearch({ dish, city, more: true })}>Search for more places</TextButton>
            </Typography>
          )}
          {problem && (
            <Typography sx={{ my: 1 }}>
              {lost ? LOST : "The search stopped early."} There may be more dishes. <TextButton onClick={again}>Search again</TextButton>
            </Typography>
          )}
          {held > 0 && (
            <Box sx={{ position: "sticky", top: 0, zIndex: 2, py: 1 }}>
              <Button fullWidth variant="contained" onClick={showNew} sx={DARK}>
                Show {dishCount(held, "new ")}
              </Button>
            </Box>
          )}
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
      ) : searching ? (
        <Looking dish={dish} google />
      ) : problem ? (
        <Message title="The search did not work" text={problem}>
          <Button variant="contained" onClick={again}>
            Try again
          </Button>
        </Message>
      ) : (
        <NothingFound saved={saved} answer={answer} noMenu={noMenu.length} onSearch={onSearch} />
      )}
      {!!page.maybe?.length && <MaybeList places={located ? byDistance(page.maybe) : page.maybe} located={located} />}
      {/* These come at the end of the search, so nothing moves before */}
      {!searching && (
        <>
          <PlaceLinks title="No menu online, ask the cafe" places={noMenu} />
          <PlaceLinks title="We could not check" places={failed} />
          {!excluded.length && <GoogleSummary google={answer.google} />} {/* its text can name hidden food */}
        </>
      )}
    </Box>
  );
}

/** The saved search, kept up to date while the API still searches. */
function useLive(saved: Saved, fromHistory: boolean, noLocation: boolean) {
  const [first] = useState(saved); // the stored search changes with every answer
  const [resumed] = useState(fromHistory);
  const [answer, setAnswer] = useState<Answer>(saved.answer);
  const [lost, setLost] = useState(false);
  const [located, setLocated] = useState(saved.located);
  const [here, setHere] = useState(() => (saved.located ? lastPosition() : null));
  const [locating, setLocating] = useState(false);
  const [noPosition, setNoPosition] = useState(noLocation);

  useEffect(() => {
    update(first.id, located ? withDistances(answer, here) : withoutDistances(answer), located);
  }, [first, answer, here, located]);

  useEffect(() => {
    const { id, state } = first.answer;
    if (!id || state !== "searching") return;
    let stop: (() => void) | undefined;
    let left = false;
    (async () => {
      // After a reload, ask for the position before the new places arrive
      if (first.located && !lastPosition() && mayLocate()) {
        const position = await locate();
        if (left) return;
        setHere(position);
      }
      stop = poll(id, resumed ? 0 : EVERY, setAnswer, (unknown) => {
        if (unknown) setAnswer((old) => ({ ...old, state: "failed", error: STOPPED }));
        else setLost(true);
      });
    })();
    return () => {
      left = true;
      stop?.();
    };
  }, [first, resumed]);

  async function setLocation(on: boolean) {
    if (locating) return;
    store(LOCATION, on ? "yes" : "no");
    setNoPosition(false);
    if (!on) {
      forgetPosition();
      setHere(null);
      setLocated(false);
      return;
    }
    setLocating(true);
    const position = await locate();
    setLocating(false);
    if (position) {
      setHere(position);
      setLocated(true);
    } else setNoPosition(true);
  }

  return { answer, lost, located, here, locating, noPosition, setLocation };
}

/** Before the first dish. A search that goes on after the first answer is asking Google. */
export function Looking({ dish, google = false }: { dish: string; google?: boolean }) {
  return (
    <Box sx={{ pb: 2 }}>
      <Box sx={{ display: "grid", justifyItems: { xs: "center", sm: "start" }, pt: 1.5, pb: 2.5 }}>
        <Image src="/paella-filling.svg" alt="" width={226} height={226} loading="eager" />
      </Box>
      <Typography variant="h2" component="h1" sx={{ overflowWrap: "anywhere" }}>
        Looking for {dish}
      </Typography>
      <Typography color="textSecondary" sx={{ mt: 0.75, maxWidth: 560 }}>
        {google
          ? "We are asking Google and reading menus now. Dishes appear here as we find them."
          : "We are looking through the menus we have already read."}
      </Typography>
    </Box>
  );
}

function StillLooking({ answer: { checked, total } }: { answer: Answer }) {
  return (
    <Box sx={{ display: "grid", gridTemplateColumns: "60px minmax(0, 1fr)", gap: 1.75, alignItems: "center", bgcolor: RICE, borderRadius: "24px", p: "14px 18px 14px 14px", mt: 1.5, mb: 0.5, maxWidth: 720 }}>
      <Image src="/paella-filling.svg" alt="" width={60} height={60} loading="eager" />
      <div>
        <Typography sx={{ fontWeight: 700, lineHeight: 1.3 }}>
          Still looking: {total == null ? "asking Google" : `${checked ?? 0} of ${total} places checked`}
        </Typography>
        <Typography variant="body2">We are reading menus now. This can take a few minutes.</Typography>
      </div>
    </Box>
  );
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
            <Link href={place.maps_url ?? undefined} target="_blank" rel="noopener" variant="body2" sx={{ display: "flex", alignItems: "flex-start", minHeight: 44, pt: 0.25 }}>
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

function Distance({ metres }: { metres?: number | null }) {
  if (metres == null) return null;
  return (
    <Box component="span" sx={{ color: "primary.main", whiteSpace: "nowrap" }}>
      {formatDistance(metres)}
    </Box>
  );
}

export function Message({ title, text, children }: { title: string; text: string; children?: React.ReactNode }) {
  return (
    <Box sx={{ pt: 1, maxWidth: 560 }}>
      <Typography variant="h2" component="h1">
        {title}
      </Typography>
      <Typography color="textSecondary" sx={{ mt: 0.75, mb: 2 }}>
        {text}
      </Typography>
      {children}
    </Box>
  );
}

function NothingFound({ saved: { dish, city }, answer, noMenu, onSearch }: { saved: Saved; answer: Answer; noMenu: number; onSearch: Props["onSearch"] }) {
  const count = answer.places.length;
  return (
    <Box sx={{ maxWidth: 560 }}>
      <Typography variant="h2" component="h1" sx={{ mt: 1, overflowWrap: "anywhere" }}>
        {count || answer.maybe?.length ? `No ${dish} on the menus we read` : `No places found for ${dish}`}
      </Typography>
      <Typography color="textSecondary" sx={{ my: 1 }}>
        {count > 0 && `We checked ${count} ${count === 1 ? "place" : "places"} in ${city}. `}
        {noMenu > 0 && `${noMenu} of them ${noMenu === 1 ? "has" : "have"} no menu online and may still serve it.`}
        {count === 0 && "Try a simpler name for the dish, or another city."}
      </Typography>
      {answer.similar?.length > 0 && (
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
          {place.maps_url ? (
            <Link href={place.maps_url} target="_blank" rel="noopener" variant="body2" sx={{ lineHeight: "24px" }}>
              {place.address ?? "Open in Google Maps"}
            </Link>
          ) : (
            <Typography variant="body2">{place.address ?? "No address"}</Typography>
          )}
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
  if (dish.price == null)
    return (
      <Box sx={{ ...base, border: "2px dashed", borderColor: "text.secondary", borderRadius: "50%", color: "text.secondary", fontSize: 14, fontWeight: 700, lineHeight: 1.05 }}>
        No
        <br />
        price
      </Box>
    );
  const text = formatPrice(dish.price, dish.currency);
  return (
    <Box sx={{ ...base, background: "url(/price-pan.svg) center / contain no-repeat", fontFamily: "var(--font-display)", fontSize: text.length > 7 ? 11 : text.length > 5 ? 14 : 16, whiteSpace: "nowrap" }}>
      {text}
    </Box>
  );
}

function PlaceLinks({ title, places }: { title: string; places: Answer["places"] }) {
  if (!places.length) return null;
  return (
    <Box component="section" sx={{ pt: 2 }}>
      <Typography component="h2" sx={{ fontWeight: 700 }}>
        {title}
      </Typography>
      <SourceList places={places} />
    </Box>
  );
}

function SourceList({ places, start }: { places: { name: string; maps_url: string | null }[]; start?: number }) {
  return (
    <Box component={start === undefined ? "ul" : "ol"} start={start} sx={{ m: 0, pl: 2.75, "& li": { py: 0.5 } }}>
      {places.map((place, index) => (
        <li key={index}>{place.maps_url ? <Link href={place.maps_url} target="_blank" rel="noopener">{place.name}</Link> : place.name}</li>
      ))}
    </Box>
  );
}

function GoogleSummary({ google }: { google: Answer["google"] }) {
  if (!google.summary) return null;
  return (
    <Accordion disableGutters elevation={0} sx={{ mt: 1.5, maxWidth: 720, "&::before": { display: "none" } }}>
      <AccordionSummary expandIcon={<ExpandMoreIcon />} sx={{ px: 0, fontWeight: 700 }}>
        Google&apos;s summary and sources
      </AccordionSummary>
      <AccordionDetails sx={{ px: 0 }}>
        <Typography sx={{ whiteSpace: "pre-line", overflowWrap: "anywhere" }}>
          {google.summary.split("**").map((part, index) => (index % 2 ? <b key={index}>{part}</b> : part))}
        </Typography>
        <Typography component="h3" sx={{ fontWeight: 700, mt: 2 }}>
          Sources: Google Maps
        </Typography>
        <SourceList places={google.sources} start={0} />
      </AccordionDetails>
    </Accordion>
  );
}
