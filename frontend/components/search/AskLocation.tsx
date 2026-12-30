import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import MyLocationIcon from "@mui/icons-material/MyLocation";
import text from "@/lib/text";
import styles from "@/assets/styles/AskLocation.module.scss";

export default function AskLocation({ onAnswer }: { onAnswer: (answer: "yes" | "no") => void }) {
  return (
    <section className={styles.section}>
      <Typography variant="h2" component="h1">
        {text.askLocation.title}
      </Typography>
      <Typography className={styles.reason}>{text.askLocation.reason}</Typography>
      <Button
        fullWidth
        variant="contained"
        startIcon={<MyLocationIcon />}
        onClick={() => onAnswer("yes")}
        className={styles.yes}
      >
        {text.askLocation.yes}
      </Button>
      <Button fullWidth color="inherit" onClick={() => onAnswer("no")} className={styles.no}>
        {text.askLocation.no}
      </Button>
    </section>
  );
}
