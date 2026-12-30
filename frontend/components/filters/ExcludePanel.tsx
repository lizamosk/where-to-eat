import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import Typography from "@mui/material/Typography";
import { capitalize } from "@mui/material/utils";
import CloseIcon from "@mui/icons-material/Close";
import { allergenValues } from "@/lib/api-types";
import text from "@/lib/text";
import styles from "@/assets/styles/ExcludePanel.module.scss";

type Props = { excluded: string[]; onChange: (excluded: string[]) => void; onClose: () => void };

export default function ExcludePanel({ excluded, onChange, onClose }: Props) {
  return (
    <div className={styles.panel} onKeyDown={(event) => event.key === "Escape" && onClose()}>
      <fieldset aria-describedby="exclude-note" className={styles.fieldset}>
        <Typography variant="h2" component="legend" className={styles.title}>
          {text.exclude.title}
        </Typography>
        <Typography id="exclude-note" variant="body2" className={styles.note}>
          {text.exclude.note}
        </Typography>
        <div className={styles.foods}>
          {allergenValues.map((food, index) => (
            <FormControlLabel
              key={food}
              label={capitalize(food)}
              className={styles.food}
              control={
                <Checkbox
                  autoFocus={index === 0}
                  checked={excluded.includes(food)}
                  onChange={(_, checked) =>
                    onChange(allergenValues.filter((other) => (other === food ? checked : excluded.includes(other))))
                  }
                  icon={<span className={styles.tick} />}
                  checkedIcon={
                    <span className={styles.tick}>
                      <CloseIcon />
                    </span>
                  }
                  className={styles.checkbox}
                />
              }
            />
          ))}
        </div>
      </fieldset>
      <Button fullWidth variant="contained" onClick={onClose} className={styles.done}>
        {text.exclude.done}
      </Button>
    </div>
  );
}
