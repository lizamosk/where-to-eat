"use client";
import { createTheme } from "@mui/material/styles";

/** assets/styles gets these colors as variables. */
const theme = createTheme({
  cssVariables: true,
  palette: {
    primary: { main: "#0d6a5f" },
    text: { primary: "#22252b", secondary: "#5b6068" },
    divider: "#dfe3e4",
  },
  typography: { fontFamily: "var(--font-body)" },
  components: {
    MuiButtonBase: { defaultProps: { disableRipple: true } },
    MuiButton: { defaultProps: { disableElevation: true } },
    MuiLink: { defaultProps: { color: "inherit" } },
  },
});

export default theme;
