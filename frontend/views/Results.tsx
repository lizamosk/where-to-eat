import { useRef } from "react";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import TextButton from "@/components/TextButton";
import FilterBar from "@/components/filters/FilterBar";
import MaybeList from "@/components/places/MaybeList";
import PlaceList from "@/components/places/PlaceList";
import NothingFound from "@/components/search/NothingFound";
import { useDistances, useResults } from "@/hooks/results";
import { byDistance, type Query } from "@/lib/discover";
import { formatDate } from "@/lib/format";
import { canLocate } from "@/lib/location";
import type { SavedSearch } from "@/lib/storage";
import text, { fill } from "@/lib/text";
import styles from "@/assets/styles/Results.module.scss";

type Props = {
  saved: SavedSearch;
  fromHistory: boolean;
  locationFailed: boolean;
  onSearch: (query: Query) => void;
};

export default function Results({ saved, fromHistory, locationFailed: failedBefore, onSearch }: Props) {
  const { city, dish } = saved;
  const { answer, located, locating, locationFailed, toggleLocation } = useDistances(saved, failedBefore);
  const results = useResults({ answer, located, dish });
  const { filters, changeFilters, relaxedFilters } = results;
  const title = useRef<HTMLHeadingElement>(null);
  const locationLabel = located ? text.results.stopLocation : text.results.useLocation;

  return (
    <>
      {fromHistory && (
        <Typography variant="body2" color="textSecondary">
          {fill(text.results.saved, { date: formatDate(saved.at) })}{" "}
          <TextButton onClick={() => onSearch({ dish, city })}>{text.results.searchAgain}</TextButton>
        </Typography>
      )}
      <div role="status" className="visually-hidden">
        {results.status}
      </div>
      {results.isEmpty ? (
        <NothingFound saved={saved} onSearch={onSearch} />
      ) : (
        <>
          <FilterBar places={answer.places} filters={filters} onChange={changeFilters} />
          <div className={styles.top}>
            <Typography variant="h2" component="h1" ref={title} tabIndex={-1} className={styles.title}>
              {results.title}
            </Typography>
            {!results.allHidden && (
              <Typography variant="body2" color="textSecondary">
                {results.note}
              </Typography>
            )}
            {canLocate() && (
              <TextButton onClick={toggleLocation}>{locating ? text.results.locating : locationLabel}</TextButton>
            )}
          </div>
          {locationFailed && (
            <Typography variant="body2" className={styles.locationFailed}>
              {text.results.locationFailed}
            </Typography>
          )}
          {results.allHidden ? (
            <Button
              variant="outlined"
              color="inherit"
              onClick={() => {
                changeFilters(relaxedFilters);
                title.current?.focus(); // the button goes away
              }}
            >
              {relaxedFilters.excluded.length ? text.results.removeFilters : text.results.showAll}
            </Button>
          ) : (
            <PlaceList places={results.places} searchedDish={dish} highlightBest={results.highlightBest} />
          )}
        </>
      )}
      {answer.maybe.length > 0 && <MaybeList places={byDistance(answer.maybe)} />}
    </>
  );
}
