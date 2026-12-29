"use client";
import NextLink from "next/link";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Link from "@mui/material/Link";
import Skeleton from "@mui/material/Skeleton";
import Typography from "@mui/material/Typography";
import ChevronRightIcon from "@mui/icons-material/ChevronRight";
import { type Answer, dishCount } from "@/lib/discover";
import { formatDate, useRecent } from "@/lib/storage";
import Header from "./Header";

function countDishes({ places, state }: Answer) {
  const count = places.reduce((sum, place) => sum + place.dishes.length, 0);
  if (count) return dishCount(count);
  return state === "searching" || state === "failed" ? "Not finished" : "Nothing found";
}

export default function Recent() {
  const recent = useRecent();
  return (
    <Container maxWidth="sm" sx={{ px: { xs: 2.5, sm: 5 }, pb: 6 }}>
      <Header page="recent" />
      <main>
        <Typography variant="h1" sx={{ mt: 1, mb: 1.5 }}>
          Recent searches
        </Typography>
        {recent?.length === 0 ? (
          <>
            <Typography color="textSecondary" sx={{ mb: 2 }}>
              Your last 20 searches will be here with their results, so you can open them again without a new search. They stay in this browser.
            </Typography>
            <Button component={NextLink} href="/" variant="contained">
              Search for a dish
            </Button>
          </>
        ) : (
          <Box component="ul" sx={{ listStyle: "none", m: 0, p: 0 }}>
            {!recent && [0, 1, 2, 3].map((n) => <Skeleton key={n} component="li" height={68} />)}
            {recent?.map((search) => (
              <Box component="li" key={search.id} sx={{ borderBottom: 1, borderColor: "divider" }}>
                <Link
                  component={NextLink}
                  href={`/?s=${search.id}`}
                  underline="none"
                  sx={{ display: "flex", alignItems: "center", gap: 1, py: 1.5, "&:hover b": { textDecoration: "underline" } }}
                >
                  <Box sx={{ flex: 1, minWidth: 0, overflowWrap: "anywhere" }}>
                    <Box component="b" sx={{ fontSize: 17 }}>
                      {search.dish[0].toUpperCase() + search.dish.slice(1)}
                    </Box>
                    <Typography variant="body2" color="textSecondary">
                      {search.city}, {formatDate(search.at)}
                    </Typography>
                  </Box>
                  <Typography variant="body2" color="textSecondary" sx={{ whiteSpace: "nowrap" }}>
                    {countDishes(search.answer)}
                  </Typography>
                  <ChevronRightIcon />
                </Link>
              </Box>
            ))}
          </Box>
        )}
      </main>
    </Container>
  );
}
