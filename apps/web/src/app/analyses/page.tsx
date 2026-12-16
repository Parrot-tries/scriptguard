"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import {
  fetchJson,
  formatBytes,
  formatDateTime,
  listAnalyses,
  type AnalysisState,
  type AnalysisSummary,
} from "@/lib/api";
import { EmptyState, PageHeader, StatusPill } from "@/components/ui";

const FILTERS: { value: "all" | AnalysisState; label: string }[] = [
  { value: "all", label: "All" },
  { value: "queued", label: "Queued" },
  { value: "running", label: "Running" },
  { value: "completed", label: "Completed" },
  { value: "failed", label: "Failed" },
  { value: "cancelled", label: "Cancelled" },
];

const PAGE_SIZE = 10;

export default function AnalysesPage(): ReactNode {
  const [items, setItems] = useState<AnalysisSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState<"all" | AnalysisState>("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const body = await listAnalyses({
        limit: PAGE_SIZE,
        offset,
        status: filter === "all" ? undefined : filter,
      });
      setItems(body.items);
      setTotal(body.total);
      setError(null);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not load analysis history.");
    } finally {
      setLoading(false);
    }
  }, [filter, offset]);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load]);

  const hasActive = items.some((item) => item.status === "queued" || item.status === "running");
  useEffect(() => {
    if (!hasActive) return;
    const timer = window.setInterval(() => {
      void load();
    }, 2500);
    return () => window.clearInterval(timer);
  }, [hasActive, load]);

  function changeFilter(value: "all" | AnalysisState) {
    setFilter(value);
    setOffset(0);
  }

  return (
    <div>
      <PageHeader
        eyebrow="History"
        title="Inspection record"
        description="Every upload keeps its inputs, settings, report, and rendered artifacts until you delete it. This is a local single-user history."
        actions={
          <Link href="/upload" className="btn-accent">
            New inspection
          </Link>
        }
      />

      <div className="mb-4 flex flex-wrap items-center gap-1 border-b border-paper-300 pb-2">
        {FILTERS.map((item) => (
          <button
            key={item.value}
            type="button"
            onClick={() => changeFilter(item.value)}
            className={`rounded-md px-3 py-1.5 text-sm font-medium ${
              filter === item.value ? "bg-ink-900 text-paper-50" : "text-ink-500 hover:bg-paper-200/70 hover:text-ink-800"
            }`}
          >
            {item.label}
          </button>
        ))}
        <span className="ml-auto text-xs text-ink-400">
          {loading ? "Loading…" : `${total} record${total === 1 ? "" : "s"}`}
        </span>
      </div>

      {error ? (
        <div role="alert" className="mb-4 rounded-lg border border-clay-500/40 bg-clay-50 p-4 text-sm text-clay-600">
          {error}{" "}
          <button type="button" onClick={() => void load()} className="font-semibold underline">
            Retry
          </button>
        </div>
      ) : null}

      {loading && items.length === 0 ? (
        <div className="panel p-10 text-center text-sm text-ink-500">Loading inspections…</div>
      ) : items.length === 0 ? (
        <EmptyState
          title={filter === "all" ? "No inspections yet" : `No ${filter} inspections`}
          description="Upload a source document and its exported PDF to create the first evidence-backed report."
          action={
            <Link href="/upload" className="btn-accent">
              Start an inspection
            </Link>
          }
        />
      ) : (
        <div className="panel overflow-hidden">
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Document</th>
                  <th>State</th>
                  <th>Verdict</th>
                  <th>Findings</th>
                  <th>Created</th>
                  <th className="text-right">Open</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <Link href={`/analyses/${item.id}`} className="font-semibold text-ink-800 hover:text-ember-700">
                        {item.primary.filename}
                      </Link>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-ink-400">
                        <span className="chip">{item.primary.format}</span>
                        <span>{formatBytes(item.primary.size_bytes)}</span>
                        <span className="font-mono">{item.id}</span>
                      </div>
                    </td>
                    <td>
                      <StatusPill status={item.status} />
                    </td>
                    <td>
                      {item.summary.status ? (
                        <StatusPill status={item.summary.status} />
                      ) : (
                        <span className="text-xs text-ink-400">—</span>
                      )}
                      {item.summary.needs_ocr ? (
                        <span className="ml-1.5 rounded border border-ember-500/40 bg-ember-50 px-1.5 py-0.5 font-mono text-[10px] text-ember-700">
                          OCR
                        </span>
                      ) : null}
                    </td>
                    <td className="tabular-nums text-ink-600">{item.summary.findings_count ?? "—"}</td>
                    <td className="whitespace-nowrap text-xs text-ink-500">{formatDateTime(item.created_at)}</td>
                    <td className="text-right">
                      <Link href={`/analyses/${item.id}`} className="text-sm font-semibold text-jade-700 hover:underline">
                        Report →
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {total > PAGE_SIZE ? (
        <div className="mt-4 flex items-center justify-between text-sm">
          <button
            type="button"
            className="btn-ghost"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
          >
            Previous
          </button>
          <span className="text-xs text-ink-400">
            {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
          </span>
          <button
            type="button"
            className="btn-ghost"
            disabled={offset + PAGE_SIZE >= total}
            onClick={() => setOffset(offset + PAGE_SIZE)}
          >
            Next
          </button>
        </div>
      ) : null}
    </div>
  );
}
