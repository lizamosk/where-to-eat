import { capitalize } from "@mui/material/utils";
import { boldWords, type Dish } from "@/lib/discover";
import text from "@/lib/text";

export default function Ingredients({ dish, searchedDish }: { dish: Dish; searchedDish: string }) {
  if (!dish.ingredients.length) return text.places.noIngredients;
  return boldWords(capitalize(dish.ingredients.join(", ")), searchedDish).map((part, index) =>
    part.bold ? <b key={index}>{part.text}</b> : part.text,
  );
}
