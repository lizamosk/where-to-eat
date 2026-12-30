import Link from "@mui/material/Link";
import styles from "@/assets/styles/TextButton.module.scss";

type Props = {
  children: React.ReactNode;
  onClick: (event: React.MouseEvent<HTMLButtonElement>) => void;
};

export default function TextButton(props: Props) {
  return <Link component="button" type="button" className={styles.button} {...props} />;
}
