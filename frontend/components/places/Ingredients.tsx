import { capitalize } from "@mui/material/utils";
import { boldWords, type Dish } from "@/lib/discover";
import text from "@/lib/text";
import styles from "@/assets/styles/places.module.scss";

export default function Ingredients({ dish, searchedDish }: { dish: Dish; searchedDish: string }) {
  if (!dish.ingredients.length) return text.places.noIngredients;
  return (
    <ul className={styles.ingredients}>
      {dish.ingredients.map((ingredient, index) => (
        <li key={index}>
          {boldWords(capitalize(ingredient), searchedDish).map((part, index) =>
            part.bold ? <b key={index}>{part.text}</b> : part.text,
          )}
        </li>
      ))}
    </ul>
  );
}
