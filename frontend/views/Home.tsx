import Image from "next/image";
import Container from "@mui/material/Container";
import Typography from "@mui/material/Typography";
import Header from "@/components/Header";
import SearchForm from "@/components/search/SearchForm";
import type { City } from "@/lib/cities";
import type { Query } from "@/lib/discover";
import text from "@/lib/text";
import styles from "@/assets/styles/Home.module.scss";

export default function Home({ cities, onSubmit }: { cities: City[]; onSubmit: (query: Query) => void }) {
  return (
    <div className={styles.home}>
      <Container maxWidth="lg">
        <Header />
      </Container>
      <main className={styles.main}>
        <div className={styles.paella}>
          <Image src="/paella.svg" alt="" width={640} height={640} preload />
        </div>
        <div className={styles.search}>
          <Typography variant="h1" className={styles.title}>
            {text.home.title}
          </Typography>
          <SearchForm large cities={cities} onSubmit={onSubmit} />
        </div>
      </main>
    </div>
  );
}
