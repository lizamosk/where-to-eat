"use client";
import NextLink from "next/link";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Skeleton from "@mui/material/Skeleton";
import Typography from "@mui/material/Typography";
import Header from "@/components/Header";
import RecentSearch from "@/components/search/RecentSearch";
import { useRecentSearches } from "@/hooks/storage";
import text from "@/lib/text";
import styles from "@/assets/styles/RecentSearches.module.scss";

export default function RecentSearches() {
  const recent = useRecentSearches();
  return (
    <Container maxWidth="sm" className={styles.page}>
      <Header page="recent" />
      <main>
        <Typography variant="h1" className={styles.title}>
          {text.recent.title}
        </Typography>
        {recent?.length === 0 ? (
          <>
            <Typography color="textSecondary" className={styles.empty}>
              {text.recent.empty}
            </Typography>
            <Button component={NextLink} href="/" variant="contained">
              {text.recent.searchDish}
            </Button>
          </>
        ) : (
          <ul className={styles.searches}>
            {!recent && [0, 1, 2, 3].map((n) => <Skeleton key={n} component="li" className={styles.loading} />)}
            {recent?.map((search) => (
              <RecentSearch key={search.id} search={search} />
            ))}
          </ul>
        )}
      </main>
    </Container>
  );
}
