import Button, { type ButtonProps } from "@mui/material/Button";
import styles from "@/assets/styles/filters.module.scss";

export default function FilterButton({ active, ...props }: ButtonProps & { active: boolean }) {
  return <Button color="inherit" className={`${styles.filterButton} ${active ? styles.active : ""}`} {...props} />;
}
