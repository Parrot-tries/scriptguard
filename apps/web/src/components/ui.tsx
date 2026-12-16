import Link from "next/link";
import type { ReactNode } from "react";
import type { AnalysisState, CheckStatus, Severity } from "@/lib/api";
import { statusLabel } from "@/lib/api";

const statusStyles: Record<string, string> = {
  PASS: "border-jade-500/40 bg-jade-50 text-jade-700",
  WARNING: "border-ember-500/45 bg-ember-50 text-ember-700",
  FAIL: "border-clay-500/45 bg-clay-50 text-clay-600",
  NOT_TESTED: "border-ink-400/35 bg-paper-200 text-ink-600",
  queued: "border-ink-400/35 bg-paper-200 text-ink-600",
  running: "border-ember-500/45 bg-ember-50 text-ember-700",
  completed: "border-jade-500/40 bg-jade-50 text-jade-700",
  failed: "border-clay-500/45 bg-clay-50 text-clay-600",
  cancelled: "border-ink-400/35 bg-paper-200 text-ink-600",
};

const severityStyles: Record<Severity, string> = {
  FAIL: "border-clay-500/45 bg-clay-50 text-clay-600",
  WARNING: "border-ember-500/45 bg-ember-50 text-ember-700",
  INFO: "border-jade-500/40 bg-jade-50 text-jade-700",
};

export function StatusPill({ status }: { status: CheckStatus | AnalysisState | string }): ReactNode {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[11px] font-semibold tracking-wide ${
        statusStyles[status] ?? statusStyles.NOT_TESTED
      }`}
    >
      {status === "running" ? <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" aria-hidden="true" /> : null}
      {statusLabel(status)}
    </span>
  );
}

export function SeverityPill({ severity }: { severity: Severity }): ReactNode {
  return (
    <span className={`inline-flex rounded border px-2 py-0.5 font-mono text-[11px] font-semibold ${severityStyles[severity]}`}>
      {severity}
    </span>
  );
}

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
}): ReactNode {
  return (
    <div className="mb-7 flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
      <div className="min-w-0">
        {eyebrow ? <p className="eyebrow mb-2">{eyebrow}</p> : null}
        <h1 className="font-display text-3xl font-bold tracking-tight text-ink-900 sm:text-4xl">{title}</h1>
        {description ? <p className="mt-2 max-w-3xl text-sm leading-6 text-ink-600">{description}</p> : null}
      </div>
      {actions ? <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}): ReactNode {
  return (
    <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-paper-400 bg-paper-100/50 px-6 py-12 text-center">
      <h2 className="font-display text-lg font-semibold text-ink-800">{title}</h2>
      <p className="mt-2 max-w-md text-sm leading-6 text-ink-500">{description}</p>
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

export function StatCard({ label, value, hint }: { label: string; value: ReactNode; hint?: string }): ReactNode {
  return (
    <div className="panel p-4">
      <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-500">{label}</p>
      <p className="mt-1.5 font-display text-2xl font-bold tabular-nums text-ink-900">{value}</p>
      {hint ? <p className="mt-1 text-xs leading-5 text-ink-500">{hint}</p> : null}
    </div>
  );
}

export function BackLink({ href, children }: { href: string; children: ReactNode }): ReactNode {
  return (
    <Link href={href} className="text-sm font-medium text-ink-500 hover:text-ink-800">
      ← {children}
    </Link>
  );
}

export function NoteList({ notes }: { notes: string[] }): ReactNode {
  if (!notes.length) return null;
  return (
    <ul className="space-y-1.5 text-xs leading-5 text-ink-500">
      {notes.map((note) => (
        <li key={note} className="flex gap-2">
          <span aria-hidden="true" className="text-ember-600">
            –
          </span>
          <span>{note}</span>
        </li>
      ))}
    </ul>
  );
}
