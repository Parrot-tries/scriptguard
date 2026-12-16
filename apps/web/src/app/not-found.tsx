import Link from "next/link";
import type { ReactNode } from "react";

export default function NotFound(): ReactNode {
  return (
    <div className="mx-auto max-w-xl py-16 text-center">
      <p className="eyebrow">404</p>
      <h1 className="mt-2 font-display text-3xl font-bold tracking-tight text-ink-900">Page not found</h1>
      <p className="mt-3 text-sm leading-6 text-ink-600">
        That route does not exist. The analysis you were looking for may have been deleted, or the link may be malformed.
      </p>
      <div className="mt-6 flex justify-center gap-2">
        <Link href="/" className="btn-primary">
          Home
        </Link>
        <Link href="/analyses" className="btn-ghost">
          History
        </Link>
      </div>
    </div>
  );
}
