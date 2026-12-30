import type { MouseEvent } from "react";
import { flushSync } from "react-dom";
import Button from "@mui/material/Button";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import text from "@/lib/text";
import styles from "@/assets/styles/places.module.scss";

type Props = { open: boolean; label: string; onToggle: () => void };

export default function ShowMoreButton({ open, label, onToggle }: Props) {
  function toggle({ currentTarget }: MouseEvent<HTMLButtonElement>) {
    const card = currentTarget.closest("[role=listitem]");
    flushSync(onToggle);
    if (open && card && card.getBoundingClientRect().top < 0) card.scrollIntoView();
  }

  return (
    <Button fullWidth aria-expanded={open} endIcon={<ExpandMoreIcon />} onClick={toggle} className={styles.showMore}>
      {open ? text.places.showLess : label}
    </Button>
  );
}
