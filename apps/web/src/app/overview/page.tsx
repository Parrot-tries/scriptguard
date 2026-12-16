import Link from "next/link";
import type { ReactNode } from "react";
import { formatDateTime, type AnalysisSummary } from "@/lib/api";
import { EmptyState, PageHeader, StatusPill } from "@/components/ui";

export const dynamic = "force-dynamic";

export const metadata = { title: "Overview" };

const API_URL = process.env.SCRIPTGUARD_API_URL ?? "http://127.0.0.1:8901";

interface HealthBody {
  status: string;
  version?: string;
  database?: string;
  worker_started?: boolean;
  queue_depth?: number;
}

interface DashboardData {
  health: HealthBody | null;
  items: AnalysisSummary[];
  total: number;
  offline: boolean;
}

async function loadDashboard(): Promise<DashboardData> {
  try {
    const [healthResponse, listResponse] = await Promise.all([
      fetch(`${API_URL}/api/health`, { cache: "no-store" }),
      fetch(`${API_URL}/api/analyses?limit=6`, { cache: "no-store" }),
    ]);
    const health = healthResponse.ok ? ((await healthResponse.json()) as HealthBody) : null;
    const list = listResponse.ok
      ? ((await listResponse.json()) as { items: AnalysisSummary[]; total: number })
      : { items: [], total: 0 };
    return { health, items: list.items, total: list.total, offline: !healthResponse.ok && !listResponse.ok };
  } catch {
    return { health: null, items: [], total: 0, offline: true };
  }
}

export default async function OverviewPage(): Promise<ReactNode> {
  const { health, items, total, offline } = await loadDashboard();

  return (
    <div>
      <PageHeader
        eyebrow="Workspace"
        title="Document integrity, checked."
        description="A local-first console for verifying that exported documents still say exactly what you authored: text layer, Unicode, shaping, fonts, and rendered pages."
        actions={
          <>
            <Link href="/upload" className="btn-accent">
              New inspection
            </Link>
            <Link href="/analyses" className="btn-ghost">
              History
            </Link>
          </>
        }
      />

      <section aria-label="Service status" className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[
          {
            label: "API",
            value: health ? (health.status === "ok" ? "Online" : health.status) : "Unreachable",
            hint: health?.version ? `scriptguard ${health.version}` : "Start the FastAPI service on port 8901",
          },
          {
            label: "Database",
            value: health?.database === "ok" ? "Ready" : "Unknown",
            hint: "SQLite history and settings",
          },
          {
            label: "Worker",
            value: health?.worker_started ? "Started" : "Idle",
            hint: `${health?.queue_depth ?? 0} queued`,
          },
          {
            label: "Inspections",
            value: total,
            hint: "Stored on this machine",
          },
        ].map((card) => (
          <div key={card.label} className="panel px-4 py-3">
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-500">{card.label}</p>
            <p className="mt-1 font-display text-xl font-bold text-ink-900">{card.value}</p>
            <p className="mt-0.5 text-xs leading-5 text-ink-500">{card.hint}</p>
          </div>
        ))}
      </section>

      {offline ? (
        <div role="status" className="mb-6 rounded-lg border border-clay-500/35 bg-clay-50 px-4 py-3 text-sm leading-6 text-clay-600">
          The API at <span className="font-mono text-xs">{API_URL}</span> is not responding. History and live status
          appear once the FastAPI service is running.
        </div>
      ) : null}

      <section aria-labelledby="actions-heading" className="mb-8">
        <h2 id="actions-heading" className="font-display text-lg font-semibold text-ink-900">
          Start here
        </h2>
        <div className="mt-3 grid gap-4 md:grid-cols-3">
          {[
            {
              href: "/upload",
              title: "Inspect a document pair",
              body: "Upload the authored source and its exported PDF, then review Unicode, shaping, fonts, and exact diffs.",
            },
            {
              href: "/analyses",
              title: "Review the record",
              body: "Reopen any stored inspection with its inputs, settings, rendered pages, and downloadable reports.",
            },
            {
              href: "/docs",
              title: "Read the method",
              body: "What each check proves, how verdicts are ordered, and which limits are deliberate.",
            },
          ].map((action) => (
            <Link key={action.href} href={action.href} className="panel group p-5 transition-colors hover:border-ember-500/50">
              <h3 className="font-display text-base font-semibold text-ink-900 group-hover:text-ember-700">{action.title}</h3>
              <p className="mt-2 text-sm leading-6 text-ink-600">{action.body}</p>
            </Link>
          ))}
        </div>
      </section>

      <section aria-labelledby="recent-heading" className="panel p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 id="recent-heading" className="font-display text-lg font-semibold text-ink-900">
              Recent inspections
            </h2>
            <p className="text-sm text-ink-500">Stored locally; every report stays attached to its inputs.</p>
          </div>
          <Link href="/analyses" className="btn-ghost">
            Full history
          </Link>
        </div>
        <div className="mt-4">
          {items.length === 0 ? (
            <EmptyState
              title="No inspections yet"
              description="Pair a source document with its exported PDF to produce the first report."
              action={
                <Link href="/upload" className="btn-accent">
                  Run an inspection
                </Link>
              }
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="table-base">
                <thead>
                  <tr>
                    <th>Document</th>
                    <th>Status</th>
                    <th>Findings</th>
                    <th>Created</th>
                    <th aria-label="Open" />
                  </tr>
                </thead>
                <tbody>
                  {items.map((item) => (
                    <tr key={item.id}>
                      <td>
                        <Link href={`/analyses/${item.id}`} className="font-medium text-ink-800 hover:text-ember-700">
                          {item.primary.filename}
                        </Link>
                        <p className="font-mono text-[11px] text-ink-400">{item.id}</p>
                      </td>
                      <td>
                        <StatusPill status={item.status} />
                      </td>
                      <td>{item.summary.findings_count ?? "—"}</td>
                      <td className="whitespace-nowrap text-xs text-ink-500">{formatDateTime(item.created_at)}</td>
                      <td className="whitespace-nowrap text-right">
                        <Link href={`/analyses/${item.id}`} className="text-sm font-medium text-ember-700 hover:text-ember-900">
                          Open
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>

      <section aria-label="Principles" className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[
          ["No OCR", "Image-only PDFs are reported as needing OCR and left unread."],
          ["No synthesis", "The exported PDF must be supplied; nothing is generated."],
          ["Exact diffs", "Comparison is codepoint and grapheme level, never paraphrase."],
          ["Local-only", "Files stay on this machine; no account and no cloud processing."],
        ].map(([title, body]) => (
          <div key={title} className="panel-flat p-4">
            <p className="text-sm font-semibold text-ink-800">{title}</p>
            <p className="mt-1 text-xs leading-5 text-ink-500">{body}</p>
          </div>
        ))}
      </section>
    </div>
  );
}
