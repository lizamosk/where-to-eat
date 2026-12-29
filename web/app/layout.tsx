import type { Metadata, Viewport } from "next";
import { Hind, Paytone_One } from "next/font/google";
import { AppRouterCacheProvider } from "@mui/material-nextjs/v16-appRouter";
import CssBaseline from "@mui/material/CssBaseline";
import Link from "@mui/material/Link";
import { ThemeProvider } from "@mui/material/styles";
import Typography from "@mui/material/Typography";
import theme from "@/lib/theme";

const display = Paytone_One({ weight: "400", subsets: ["latin", "latin-ext"], variable: "--font-display" });
const body = Hind({ weight: ["400", "600", "700"], subsets: ["latin", "latin-ext"], variable: "--font-body" });

export const metadata: Metadata = {
  title: "Where to Eat",
  description: "Type a dish and see which cafes serve it, what is in it and what it costs.",
};
export const viewport: Viewport = { themeColor: "#0d6a5f" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${display.variable} ${body.variable}`}>
      <body>
        <AppRouterCacheProvider>
          <ThemeProvider theme={theme}>
            <CssBaseline />
            {children}
            <Typography component="footer" variant="body2" sx={{ p: 2.5, textAlign: "center" }}>
              Data: <Link href="https://overturemaps.org">Overture Maps</Link>, <Link href="https://www.geonames.org">GeoNames</Link>{" "}
              (<Link href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</Link>)
            </Typography>
          </ThemeProvider>
        </AppRouterCacheProvider>
      </body>
    </html>
  );
}
