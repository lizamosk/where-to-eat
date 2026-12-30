import Typography from "@mui/material/Typography";
import styles from "@/assets/styles/PageMessage.module.scss";

export default function PageMessage({
  title,
  details,
  children,
}: {
  title: string;
  details: string;
  children?: React.ReactNode;
}) {
  return (
    <div className={styles.message}>
      <Typography variant="h2" component="h1">
        {title}
      </Typography>
      <Typography color="textSecondary" className={styles.details}>
        {details}
      </Typography>
      {children}
    </div>
  );
}
