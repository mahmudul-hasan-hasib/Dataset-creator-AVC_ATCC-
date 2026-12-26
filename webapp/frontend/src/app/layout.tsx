import type { Metadata } from "next";
import "./globals.css";
import { AppShell } from "@/components/app-shell";
import { themeScript } from "@/lib/theme-script";

export const metadata: Metadata = {
  title: "Frame Extractor",
  description: "Extract, review and export frames from traffic videos",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // The script below may add a class to <html> before React starts.
    <html lang="en" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: themeScript }} /></head>
      <body>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
