"use client";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Header from "@/components/Header";
import PageMessage from "@/components/PageMessage";
import AskLocation from "@/components/search/AskLocation";
import SearchForm from "@/components/search/SearchForm";
import SearchLoading from "@/components/search/SearchLoading";
import { useSearch } from "@/hooks/search";
import type { City } from "@/lib/cities";
import { dishCount } from "@/lib/format";
import text, { fill } from "@/lib/text";
import Home from "./Home";
import Results from "./Results";
import styles from "@/assets/styles/Search.module.scss";

export default function Search({ cities }: { cities: City[] }) {
  const {
    unfinished,
    saved,
    query,
    isHome,
    isMissing,
    isLatest,
    locationFailed,
    foundCount,
    submit,
    answerLocation,
    runSearch,
    goHome,
  } = useSearch();

  if (isHome) return <Home cities={cities} onSubmit={submit} />;

  return (
    <Container maxWidth="lg" className={styles.page}>
      <Header onHome={goHome} />
      <div className={styles.form}>
        <SearchForm
          key={query ? `${query.dish}|${query.city}` : "empty"}
          cities={cities}
          query={query}
          onSubmit={submit}
        />
      </div>
      <div role="status" className="visually-hidden">
        {unfinished?.step === "loading" &&
          fill(text.search.looking, { dish: unfinished.query.dish, city: unfinished.query.city })}
        {unfinished?.step === "error" && unfinished.error}
        {!unfinished && foundCount > 0 && fill(text.search.found, { dishes: dishCount(foundCount) })}
      </div>
      <main>
        {unfinished?.step === "ask" && <AskLocation onAnswer={(answer) => answerLocation(unfinished.query, answer)} />}
        {unfinished?.step === "loading" && <SearchLoading dish={unfinished.query.dish} city={unfinished.query.city} />}
        {unfinished?.step === "error" && (
          <PageMessage title={text.search.failed} details={unfinished.error}>
            <Button variant="contained" onClick={() => runSearch(unfinished.query)}>
              {text.search.tryAgain}
            </Button>
          </PageMessage>
        )}
        {saved && (
          <Results
            key={saved.id}
            saved={saved}
            fromHistory={!isLatest}
            locationFailed={locationFailed}
            onSearch={submit}
          />
        )}
        {isMissing && <PageMessage title={text.search.missing} details={text.search.missingWhy} />}
      </main>
    </Container>
  );
}
