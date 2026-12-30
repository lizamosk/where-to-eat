import type { Dish } from "@/lib/discover";
import { formatPrice } from "@/lib/format";
import text from "@/lib/text";
import styles from "@/assets/styles/places.module.scss";

function sizeClass(price: string) {
  if (price.length > 7) return styles.veryLong;
  return price.length > 5 ? styles.long : "";
}

export default function PricePan({ dish }: { dish: Dish }) {
  if (dish.price_cents == null)
    return <div className={`${styles.pricePan} ${styles.empty}`}>{text.places.noPrice}</div>;
  const price = formatPrice(dish.price_cents, dish.currency);
  return <div className={`${styles.pricePan} ${sizeClass(price)}`}>{price}</div>;
}
