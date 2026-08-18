import type { Metadata, Viewport } from "next";

import { Providers } from "@/components/providers";
import "@/styles/globals.css";

/**
 * No web font is downloaded: `--font-sans` resolves to the platform UI stack. It keeps the
 * build hermetic (no network fetch at build time) and the first paint instant, which matters
 * more here than a bespoke typeface.
 */
export const metadata: Metadata = {
  title: {
    default: "havBeat — Create Your Future YOU",
    template: "%s · havBeat",
  },
  description:
    "havBeat turns what you actually do into patterns, patterns into insight, and insight into the person you are becoming.",
  applicationName: "havBeat",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#fbfcfe" },
    { media: "(prefers-color-scheme: dark)", color: "#0a0e1a" },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="font-sans">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
