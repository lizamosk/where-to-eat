import NextLink from "next/link";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import HistoryIcon from "@mui/icons-material/History";
import SearchIcon from "@mui/icons-material/Search";
import text from "@/lib/text";
import styles from "@/assets/styles/Header.module.scss";

export default function Header({ page = "search", onHome }: { page?: "search" | "recent"; onHome?: () => void }) {
  return (
    <header className={styles.header}>
      <Link component={NextLink} href="/" onClick={onHome} underline="none" variant="h3" className={styles.name}>
        {text.app.name}
      </Link>
      <Button
        component={NextLink}
        href={page === "search" ? "/recent" : "/"}
        color="inherit"
        startIcon={page === "search" ? <HistoryIcon /> : <SearchIcon />}
        className={styles.link}
      >
        {page === "search" ? text.header.recent : text.header.search}
      </Button>
    </header>
  );
}
