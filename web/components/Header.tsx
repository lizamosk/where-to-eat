"use client";
import NextLink from "next/link";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import HistoryIcon from "@mui/icons-material/History";
import SearchIcon from "@mui/icons-material/Search";

export default function Header({ page = "search", onHome }: { page?: "search" | "recent"; onHome?: () => void }) {
  return (
    <Box
      component="header"
      sx={{ position: "relative", zIndex: 1, display: "flex", justifyContent: "space-between", alignItems: "center", minHeight: 62 }}
    >
      <Link component={NextLink} href="/" onClick={onHome} underline="none" variant="h3" sx={{ py: 1.5 }}>
        Where to Eat
      </Link>
      <Button
        component={NextLink}
        href={page === "search" ? "/recent" : "/"}
        color="inherit"
        startIcon={page === "search" ? <HistoryIcon /> : <SearchIcon />}
        sx={{ mr: -1 }}
      >
        {page === "search" ? "Recent" : "Search"}
      </Button>
    </Box>
  );
}
