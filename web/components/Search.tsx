"use client";
import { useEffect, useRef, useState } from "react";
import Image from "next/image";
import { useSearchParams } from "next/navigation";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Typography from "@mui/material/Typography";
import { visuallyHidden } from "@mui/utils";
import MyLocationIcon from "@mui/icons-material/MyLocation";
import type { City } from "@/lib/cities";
import { discover, dishCount, type Query, toRows, withDistances } from "@/lib/discover";
import { canLocate, LOCATION, locate, mayLocate } from "@/lib/location";
import { readStored, remember, type Saved, store, useRecent } from "@/lib/storage";
import { DARK, RICE } from "@/lib/theme";
import Header from "./Header";
import Results from "./Results";
import SearchForm from "./SearchForm";

type Phase = { step: "ask" | "loading" | "error"; query: Query; error?: string; on: string | null };

export default function Search({ cities }: { cities: City[] }) {
  const id = useSearchParams().get("s"); // a saved search
  const recent = useRecent();
  const [phase, setPhase] = useState<Phase | null>(null);
  const [latest, setLatest] = useState<{ saved: Saved; noLocation: boolean }>();
  const turn = useRef(0);
  useEffect(() => () => void turn.current++, []); // after leaving, the answer is saved but does not open

  const isLatest = !!latest && latest.saved.id === id;
  // `latest` is for a browser that blocks storage
  const saved = recent?.find((search) => search.id === id) ?? (isLatest ? latest.saved : undefined);
  const found = isLatest ? toRows(latest.saved.answer, false).length : 0;
  const now = phase?.on === id ? phase : null; // Back and Forward leave the unfinished search
  const query = now?.query ?? saved;

  function submit(query: Query) {
    if (canLocate() && !readStored(LOCATION)) setPhase({ step: "ask", query, on: id });
    else start(query);
  }

  function answerLocation(query: Query, answer: "yes" | "no") {
    store(LOCATION, answer);
    start(query, answer === "yes");
  }

  async function start(query: Query, useLocation = mayLocate()) {
    const mine = ++turn.current;
    setPhase({ step: "loading", query, on: id });
    window.scrollTo(0, 0);
    try {
      const locating = useLocation ? locate() : null;
      const answer = await discover(query);
      const position = await locating;
      const saved = remember(query, withDistances(answer, position), !!position);
      if (mine !== turn.current) return;
      setPhase(null);
      if (new URLSearchParams(window.location.search).get("s") !== id) return;
      setLatest({ saved, noLocation: useLocation && !position });
      window.history.pushState(null, "", `/?s=${saved.id}`);
    } catch (error) {
      if (mine === turn.current) setPhase({ step: "error", query, on: id, error: (error as Error).message });
    }
  }

  function goHome() {
    turn.current++;
    setPhase(null);
  }

  if (!id && !now) return <Start cities={cities} onSubmit={submit} />;

  return (
    <Container maxWidth="lg" sx={{ px: { xs: 2.5, sm: 5 }, pb: 6 }}>
      <Header onHome={goHome} />
      <Box sx={{ maxWidth: 640, pb: 1 }}>
        <SearchForm key={query ? `${query.dish}|${query.city}` : "empty"} cities={cities} query={query} onSubmit={submit} />
      </Box>
      <Box role="status" sx={visuallyHidden}>
        {now?.step === "loading" && `Looking for ${now.query.dish} in ${now.query.city}`}
        {now?.step === "error" && now.error}
        {!now && found > 0 && `${dishCount(found)} found`}
      </Box>
      <Box component="main">
        {now?.step === "ask" && <AskLocation onAnswer={(answer) => answerLocation(now.query, answer)} />}
        {now?.step === "loading" && <Looking dish={now.query.dish} city={now.query.city} />}
        {now?.step === "error" && (
          <Message title="The search did not work" text={now.error!}>
            <Button variant="contained" onClick={() => start(now.query)}>
              Try again
            </Button>
          </Message>
        )}
        {!now && saved && (
          <Results
            key={saved.id}
            saved={saved}
            fromHistory={!isLatest}
            noLocation={isLatest && latest.noLocation}
            onSearch={submit}
          />
        )}
        {!now && !saved && recent && (
          <Message title="This search is not on this device" text="Recent searches stay in the browser where you made them. Search again to see the dishes." />
        )}
      </Box>
    </Container>
  );
}

function Start({ cities, onSubmit }: { cities: City[]; onSubmit: (query: Query) => void }) {
  return (
    <Box sx={{ bgcolor: "primary.main", color: "#fff", minHeight: "100dvh", overflow: "hidden", display: "flex", flexDirection: "column" }}>
      <Container maxWidth="lg" sx={{ px: { xs: 2.5, sm: 5 } }}>
        <Header />
      </Container>
      <Box component="main" sx={{ flex: 1, position: "relative", display: "grid", placeItems: "center", minHeight: 420, pb: "62px" }}>
        <Box sx={{ position: "absolute", top: "calc(50% - 31px)", left: "50%", width: 640, height: 640, transform: "translate(-50%, -50%)" }}>
          <Image src="/paella.svg" alt="" width={640} height={640} preload />
        </Box>
        <Box sx={{ position: "relative", width: "100%", maxWidth: 390, px: { xs: 4, sm: 5 }, color: "text.primary", textAlign: "center" }}>
          <Typography variant="h1" sx={{ mb: 2 }}>
            What do you want to eat?
          </Typography>
          <SearchForm large cities={cities} onSubmit={onSubmit} />
        </Box>
      </Box>
    </Box>
  );
}

function AskLocation({ onAnswer }: { onAnswer: (answer: "yes" | "no") => void }) {
  return (
    <Box component="section" sx={{ bgcolor: RICE, borderRadius: "24px", p: 2.75, maxWidth: 440 }}>
      <Typography variant="h2" component="h1">
        Show the closest places first?
      </Typography>
      <Typography sx={{ mt: 1, mb: 2 }}>We use your location only to sort the results. Your browser will ask you to allow it.</Typography>
      <Button
        fullWidth
        variant="contained"
        startIcon={<MyLocationIcon />}
        onClick={() => onAnswer("yes")}
        sx={{ ...DARK, minHeight: 52 }}
      >
        Use my location
      </Button>
      <Button fullWidth color="inherit" onClick={() => onAnswer("no")} sx={{ mt: 0.5 }}>
        Search without it
      </Button>
    </Box>
  );
}

function Looking({ dish, city }: Query) {
  return (
    <Box sx={{ pb: 2 }}>
      <Box sx={{ display: "grid", justifyItems: { xs: "center", sm: "start" }, pt: 1.5, pb: 2.5 }}>
        <Image src="/paella-filling.svg" alt="" width={226} height={226} loading="eager" />
      </Box>
      <Typography variant="h2" component="h1" sx={{ overflowWrap: "anywhere" }}>
        Looking for {dish} in {city}
      </Typography>
      <Typography color="textSecondary" sx={{ mt: 0.75, maxWidth: 560 }}>
        We are looking through the menus we have already read.
      </Typography>
    </Box>
  );
}

function Message({ title, text, children }: { title: string; text: string; children?: React.ReactNode }) {
  return (
    <Box sx={{ pt: 1, maxWidth: 560 }}>
      <Typography variant="h2" component="h1">
        {title}
      </Typography>
      <Typography color="textSecondary" sx={{ mt: 0.75, mb: 2 }}>
        {text}
      </Typography>
      {children}
    </Box>
  );
}
