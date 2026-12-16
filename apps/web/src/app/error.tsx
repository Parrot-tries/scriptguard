"use client";

import Link from "next/link";
import { useEffect } from "react";
import type { ReactNode } from "react";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}): ReactNode {
  useEffect(() => {
    // Surface the failure in the browser console; there is no remote telemetry.
    console.error(error);
  }, [error]);

  return (
    <div className="mx-auto max-w-xl py-16 text-center">
      <p className="eyebrow">Unhandled error</p>
      <h1 className="mt-2 font-display text-3xl font-bold tracking-tight text-ink-900">The interface hit an error</h1>
      <p className="mt-3 text-sm leading-6 text-ink-600">
        {error.message || "An unexpected client-side error occurred."}
        {error.digest ? <span className="mt-1 block font-mono text-[11px] text-ink-400">digest {error.digest}</span> : null}
      </p>
      <div className="mt-6 flex justify-center gap-2">
        <button type="button" onClick={reset} className="btn-primary">
          Try again
        </button>
        <Link href="/analyses" className="btn-ghost">
          History
        </Link>
      </div>
    </div>
  );
}
