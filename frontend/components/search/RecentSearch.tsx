import NextLink from "next/link";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import { capitalize } from "@mui/material/utils";
import ChevronRightIcon from "@mui/icons-material/ChevronRight";
import { allDishes } from "@/lib/discover";
import { dishCount, formatDate } from "@/lib/format";
import type { SavedSearch } from "@/lib/storage";
import text, { fill } from "@/lib/text";
import styles from "@/assets/styles/RecentSearch.module.scss";

export default function RecentSearch({ search }: { search: SavedSearch }) {
  const count = allDishes(search.answer.places).length;
  return (
    <li className={styles.search}>
      <Link component={NextLink} href={`/?s=${search.id}`} underline="none" className={styles.link}>
        <div className={styles.query}>
          <b className={styles.dish}>{capitalize(search.dish)}</b>
          <Typography variant="body2" color="textSecondary">
            {fill(text.recent.where, { city: search.city, date: formatDate(search.at) })}
          </Typography>
        </div>
        <Typography variant="body2" color="textSecondary" className={styles.count}>
          {count ? dishCount(count) : text.recent.nothing}
        </Typography>
        <ChevronRightIcon />
      </Link>
    </li>
  );
}
