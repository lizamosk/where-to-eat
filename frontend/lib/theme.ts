"use client";
import { createTheme } from "@mui/material/styles";

/** assets/styles gets these colors as variables. */
const theme = createTheme({
  cssVariables: true,
  // The device chooses the scheme
  colorSchemes: {
    light: {
      palette: {
        primary: { main: "#0d6a5f" },
        text: { primary: "#22252b", secondary: "#5b6068" },
        divider: "#dfe3e4",
      },
    },
    dark: {
      palette: {
        primary: { main: "#74cfbf" },
        text: { primary: "#f1f3f3", secondary: "#aab1b8" },
        divider: "#3b4148",
        background: { default: "#191c20", paper: "#22262b" },
      },
    },
  },
  typography: { fontFamily: "var(--font-body)" },
  components: {
    MuiButtonBase: { defaultProps: { disableRipple: true } },
    MuiButton: { defaultProps: { disableElevation: true } },
    MuiLink: { defaultProps: { color: "inherit" } },
  },
});

export default theme;
