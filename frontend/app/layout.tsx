import type { Metadata, Viewport } from "next";
import { Paytone_One, Rubik } from "next/font/google";
import { AppRouterCacheProvider } from "@mui/material-nextjs/v16-appRouter";
import CssBaseline from "@mui/material/CssBaseline";
import Link from "@mui/material/Link";
import { ThemeProvider } from "@mui/material/styles";
import Typography from "@mui/material/Typography";
import text, { fillNodes } from "@/lib/text";
import theme from "@/lib/theme";
import "@/assets/styles/global.scss";
import styles from "@/assets/styles/layout.module.scss";

// No Cyrillic in Paytone One: those letters come from Rubik, so no Arial fallback before it
const display = Paytone_One({
  weight: "400",
  subsets: ["latin", "latin-ext"],
  variable: "--font-display",
  adjustFontFallback: false,
});
const body = Rubik({ subsets: ["latin", "latin-ext"], variable: "--font-body" });

export const metadata: Metadata = {
  title: { default: text.app.name, template: `%s | ${text.app.name}` },
  description: text.app.description,
};
export const viewport: Viewport = { themeColor: "#0d6a5f" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${display.variable} ${body.variable}`}>
      <body>
        <AppRouterCacheProvider options={{ enableCssLayer: true }}>
          <ThemeProvider theme={theme}>
            <CssBaseline />
            {children}
            <Typography component="footer" variant="body2" className={styles.footer}>
              {fillNodes(text.footer.data, {
                overture: <Link href="https://overturemaps.org">{text.footer.overture}</Link>,
                geonames: <Link href="https://www.geonames.org">{text.footer.geonames}</Link>,
                license: <Link href="https://creativecommons.org/licenses/by/4.0/">{text.footer.license}</Link>,
              })}
            </Typography>
          </ThemeProvider>
        </AppRouterCacheProvider>
      </body>
    </html>
  );
}
