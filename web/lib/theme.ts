"use client";
import { createTheme } from "@mui/material/styles";

/** The weight is for Rubik: Paytone One has only one, and must not get a false bold. */
export const DISPLAY = { fontFamily: "var(--font-display), var(--font-body)", fontWeight: 800, fontSynthesis: "none" } as const;
const display = { ...DISPLAY, textWrap: "balance" } as const;

export const RICE = "#ffc72e";

const theme = createTheme({
  palette: {
    primary: { main: "#0d6a5f" },
    text: { primary: "#22252b", secondary: "#5b6068" },
    error: { main: "#b01a24" },
    divider: "#dfe3e4",
    background: { default: "#fff" },
  },
  typography: {
    fontFamily: "var(--font-body)",
    h1: { ...display, fontSize: 35, lineHeight: 1.03, letterSpacing: "-0.015em" },
    h2: { ...display, fontSize: 24, lineHeight: 1.15 },
    h3: { ...display, fontSize: 18, lineHeight: 1.2 },
    body1: { fontSize: 16, lineHeight: 1.45 },
    body2: { fontSize: 15, lineHeight: 1.4 },
    button: { fontSize: 16, fontWeight: 600, textTransform: "none" },
  },
  components: {
    MuiCssBaseline: {
      styleOverrides: {
        body: { fontVariantNumeric: "lining-nums" },
        "::selection": { background: RICE, color: "#22252b" },
        ":focus-visible": { outline: "3px solid #22252b", outlineOffset: 2 },
        "@media (prefers-reduced-motion: reduce)": { "*": { animation: "none !important" } },
      },
    },
    MuiButtonBase: { defaultProps: { disableRipple: true } },
    MuiButton: { defaultProps: { disableElevation: true }, styleOverrides: { root: { borderRadius: 26, minHeight: 48 } } },
    MuiLink: { defaultProps: { color: "inherit" }, styleOverrides: { root: { textUnderlineOffset: 3 } } },
  },
});

/** The dark button. */
export const DARK = { bgcolor: "text.primary", "&:hover": { bgcolor: "primary.main" } };

export default theme;
