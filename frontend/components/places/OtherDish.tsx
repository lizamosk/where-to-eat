import Typography from "@mui/material/Typography";
import VerifiedIcon from "@mui/icons-material/Verified";
import { type Dish, originalName } from "@/lib/discover";
import { formatPrice } from "@/lib/format";
import text from "@/lib/text";
import Ingredients from "./Ingredients";
import styles from "@/assets/styles/places.module.scss";

type Props = { dish: Dish; searchedDish: string; highlighted: boolean };

export default function OtherDish({ dish, searchedDish, highlighted }: Props) {
  const original = originalName(dish);
  return (
    <li className={styles.dish}>
      <div>
        <Typography component="div" className={styles.dishName}>
          {dish.name}
        </Typography>
        {original && <Typography variant="body2">{original}</Typography>}
        <Typography variant="body2" component="div" color="textSecondary">
          <Ingredients dish={dish} searchedDish={searchedDish} />
          {highlighted && (
            <span className={styles.bestMatch}>
              <VerifiedIcon /> {text.places.best}
            </span>
          )}
          {dish.match === "partial" && <div>{text.places.partial}</div>}
        </Typography>
      </div>
      <span className={`${styles.dishPrice} ${dish.price_cents == null ? styles.noPrice : ""}`}>
        {dish.price_cents == null ? text.places.noPrice : formatPrice(dish.price_cents, dish.currency)}
      </span>
    </li>
  );
}
