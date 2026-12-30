import NextLink from "next/link";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import { useOpenCards, useTwoColumns } from "@/hooks/places";
import { type Place, servesSearchedDish } from "@/lib/discover";
import text, { fill } from "@/lib/text";
import CardList from "./CardList";
import PlaceCard from "./PlaceCard";
import styles from "@/assets/styles/places.module.scss";

const PEEK_PLACES = 3;
const CARDS_BEFORE_PEEK = 2;
const ESTIMATED_CARD_HEIGHT = 300;
const ESTIMATED_SMALL_CARD_HEIGHT = 200;

type Props = {
  places: Place[];
  searchedDish: string;
  /** False when every place is a best match: then nothing stands out. */
  highlightBest: boolean;
};

export default function PlaceList({ places, searchedDish, highlightBest }: Props) {
  const { openCards, toggleCard } = useOpenCards();
  const twoColumns = useTwoColumns();
  const closedDishes = twoColumns ? 1 : 3; // side by side, cards of one dish have the same size
  const matching = places.filter(servesSearchedDish);
  const similar = places.filter((place) => !servesSearchedDish(place));
  const hasPeek = !twoColumns && matching.length > CARDS_BEFORE_PEEK && similar.length > 0;
  const peekShowsAll = hasPeek && similar.length <= PEEK_PLACES;
  const similarTitle = (
    <Typography variant="h2" className={styles.similarTitle}>
      {fill(text.results.onlySimilar, { dish: searchedDish })}
    </Typography>
  );

  const cardProps = (place: Place, id = place.id) => ({
    place,
    searchedDish,
    open: openCards.includes(id),
    onToggle: () => toggleCard(id),
  });
  const renderCard = (place: Place) => (
    <PlaceCard {...cardProps(place)} heading="h2" highlightBest={highlightBest} closedDishes={closedDishes} />
  );
  const renderSmallCard = (place: Place) => (
    <PlaceCard {...cardProps(place)} heading={matching.length ? "h3" : "h2"} small />
  );
  // The same place is also in the full list: opened there, it must not push the page down from here
  const renderPeekCard = (place: Place) => <PlaceCard {...cardProps(place, `peek ${place.id}`)} heading="h3" small />;

  return (
    <>
      {matching.length > 0 && (
        <CardList places={matching.slice(0, CARDS_BEFORE_PEEK)} estimatedHeight={ESTIMATED_CARD_HEIGHT}>
          {renderCard}
        </CardList>
      )}
      {hasPeek && (
        <section className={styles.peek}>
          {similarTitle}
          <CardList places={similar.slice(0, PEEK_PLACES)} estimatedHeight={ESTIMATED_SMALL_CARD_HEIGHT}>
            {renderPeekCard}
          </CardList>
          {!peekShowsAll && (
            <Link
              component={NextLink}
              href="#similar"
              // Next ignores a second click, when the address stays the same
              onClick={() => location.hash === "#similar" && document.getElementById("similar")?.scrollIntoView()}
              className={styles.seeAll}
            >
              {fill(text.places.seeAll, { count: similar.length })}
            </Link>
          )}
        </section>
      )}
      {matching.length > CARDS_BEFORE_PEEK && (
        <CardList places={matching.slice(CARDS_BEFORE_PEEK)} estimatedHeight={ESTIMATED_CARD_HEIGHT}>
          {renderCard}
        </CardList>
      )}
      {similar.length > 0 && !peekShowsAll && (
        <section
          id="similar"
          tabIndex={-1}
          className={`${styles.similar} ${matching.length ? styles.afterMatching : ""}`}
        >
          {matching.length > 0 && similarTitle}
          <CardList places={similar} estimatedHeight={ESTIMATED_SMALL_CARD_HEIGHT}>
            {renderSmallCard}
          </CardList>
        </section>
      )}
    </>
  );
}
