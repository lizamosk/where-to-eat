import Typography from "@mui/material/Typography";
import VerifiedIcon from "@mui/icons-material/Verified";
import { usePlaceCard } from "@/hooks/places";
import { isBestMatch, type Place } from "@/lib/discover";
import text from "@/lib/text";
import Ingredients from "./Ingredients";
import OtherDish from "./OtherDish";
import PlaceInfo from "./PlaceInfo";
import PricePan from "./PricePan";
import ShowMoreButton from "./ShowMoreButton";
import styles from "@/assets/styles/places.module.scss";

type Props = {
  place: Place;
  searchedDish: string;
  heading: "h2" | "h3";
  highlightBest?: boolean;
  closedDishes?: number;
  /** Closed, it has only the names, the price and the distance. The rest opens below them. */
  small?: boolean;
  open: boolean;
  onToggle: () => void;
};

export default function PlaceCard({
  place,
  searchedDish,
  heading,
  highlightBest = false,
  closedDishes = 1,
  small = false,
  open,
  onToggle,
}: Props) {
  const { topDish, original, highlighted, shownDishes, showMoreLabel } = usePlaceCard(place, {
    highlightBest,
    closedDishes,
    small,
    open,
  });
  const description = (
    <>
      {original && (
        <Typography variant="body2" className={styles.description}>
          {original}
        </Typography>
      )}
      <Typography
        variant="body2"
        component="div"
        color={highlighted ? "textPrimary" : "textSecondary"}
        className={styles.description}
      >
        <Ingredients dish={topDish} searchedDish={searchedDish} />
      </Typography>
    </>
  );
  return (
    <div className={`${styles.card} ${highlighted ? styles.highlighted : ""} ${small ? styles.small : ""}`}>
      <div className={styles.topDish}>
        <PricePan dish={topDish} />
        <div>
          <Typography variant="h3" component={heading} className={styles.topDishName}>
            {topDish.name}
          </Typography>
          {!small && description}
          {topDish.match === "partial" && (
            <Typography variant="body2" color="textSecondary">
              {text.places.partial}
            </Typography>
          )}
          {highlighted && (
            <div className={styles.badge}>
              <VerifiedIcon /> {text.places.best}
            </div>
          )}
        </div>
      </div>
      <div className={styles.place}>
        <PlaceInfo place={place} small={small} />
        {small && open && (
          <Typography variant="body2" className={styles.address}>
            {place.address}
          </Typography>
        )}
      </div>
      {(shownDishes.length > 0 || showMoreLabel) && (
        <div>
          {small && open && <div className={styles.openedDescription}>{description}</div>}
          <ul className={styles.otherDishes}>
            {shownDishes.map((dish, index) => (
              <OtherDish
                key={index}
                dish={dish}
                searchedDish={searchedDish}
                highlighted={highlightBest && isBestMatch(dish)}
              />
            ))}
          </ul>
          {showMoreLabel && <ShowMoreButton open={open} label={showMoreLabel} onToggle={onToggle} />}
        </div>
      )}
    </div>
  );
}
