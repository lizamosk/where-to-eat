import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import type { Query } from "@/lib/discover";
import type { SavedSearch } from "@/lib/storage";
import text, { fill } from "@/lib/text";
import styles from "@/assets/styles/NothingFound.module.scss";

type Props = { saved: SavedSearch; onSearch: (query: Query) => void };

export default function NothingFound({ saved: { dish, city, answer }, onSearch }: Props) {
  return (
    <div className={styles.section}>
      <Typography variant="h2" component="h1" className={styles.title}>
        {fill(text.nothingFound.title, { dish })}
      </Typography>
      <Typography color="textSecondary" className={styles.advice}>
        {text.nothingFound.advice}
      </Typography>
      {answer.similar.length > 0 && (
        <>
          <Typography component="h2" className={styles.similar}>
            {text.nothingFound.similar}
          </Typography>
          <div className={styles.dishes}>
            {answer.similar.map((name) => (
              <Button key={name} variant="outlined" onClick={() => onSearch({ dish: name, city })}>
                {name}
              </Button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
