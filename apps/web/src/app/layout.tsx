import type { Metadata } from "next";
import type { ReactNode } from "react";
import Link from "next/link";
import "./globals.css";
import { Nav } from "@/components/Nav";

export const metadata: Metadata = {
  title: {
    default: "SCRIPTGUARD — every character matters",
    template: "%s — SCRIPTGUARD",
  },
  description:
    "Deterministic multilingual document integrity checks: Unicode, Devanagari shaping, PDF fonts and text layers, source-versus-extracted comparison, and rendered-page verification.",
};

export default function RootLayout({ children }: { children: ReactNode }): ReactNode {
  return (
    <html lang="en">
      <body className="flex min-h-screen flex-col font-sans antialiased">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-ember-600 focus:px-3 focus:py-2 focus:text-paper-50"
        >
          Skip to content
        </a>
        <header className="border-b border-paper-300/80 bg-paper-50/80 backdrop-blur">
          <div className="mx-auto flex w-full max-w-6xl flex-col gap-3 px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6 lg:px-8">
            <Link href="/" className="group flex items-baseline gap-3">
              <span className="font-display text-xl font-bold tracking-tight text-ink-900">SCRIPTGUARD</span>
              <span className="hidden text-[10px] font-semibold uppercase tracking-[0.2em] text-ink-400 sm:inline">
                document integrity
              </span>
            </Link>
            <Nav />
          </div>
        </header>
        <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6 lg:px-8">
          {children}
        </main>
        <footer className="mt-8 border-t border-paper-300/80">
          <div className="mx-auto flex w-full max-w-6xl flex-col gap-2 px-4 py-6 text-xs text-ink-500 sm:flex-row sm:items-center sm:justify-between sm:px-6 lg:px-8">
            <p>
              SCRIPTGUARD runs deterministic checks locally. No OCR, no PDF synthesis, no semantic-equivalence claims.
            </p>
            <div className="flex items-center gap-4">
              <Link href="/docs" className="hover:text-ink-800">
                Documentation
              </Link>
              <a href="https://github.com/Parrot-tries/scriptguard" className="hover:text-ink-800" rel="noreferrer">
                Source
              </a>
              <a href="/api/health" className="hover:text-ink-800">
                API health
              </a>
            </div>
          </div>
        </footer>
      </body>
    </html>
  );
}
