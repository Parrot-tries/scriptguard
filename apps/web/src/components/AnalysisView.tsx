"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import {
  ApiError,
  fetchJson,
  formatDateTime,
  getAnalysis,
  type AnalysisDetail,
} from "@/lib/api";
import { BackLink, StatCard, StatusPill } from "@/components/ui";
import {
  InputSummary,
  OverviewPanel,
  PdfPanel,
  RenderingPanel,
  ShapingPanel,
  TextPanel,
  UnicodePanel,
} from "@/components/ReportPanels";

const STAGES: { id: string; label: string }[] = [
  { id: "queued", label: "Queued" },
  { id: "validate", label: "Validate inputs" },
  { id: "ingest-primary", label: "Read primary document" },
  { id: "ingest-rendered-pdf", label: "Read exported PDF" },
  { id: "ingest-reference", label: "Read reference source" },
  { id: "extraction", label: "Extraction summary" },
  { id: "unicode", label: "Unicode analysis" },
  { id: "shaping", label: "HarfBuzz shaping" },
  { id: "pdf", label: "PDF structure and fonts" },
  { id: "comparison", label: "Source/PDF comparison" },
  { id: "rendering", label: "Page rasterization" },
  { id: "finalize", label: "Write report" },
  { id: "completed", label: "Completed" },
];

type Tab = "overview" | "text" | "unicode" | "shaping" | "pdf" | "rendering";

const TABS: { id: Tab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "text", label: "Text & diff" },
  { id: "unicode", label: "Unicode" },
  { id: "shaping", label: "Shaping" },
  { id: "pdf", label: "PDF & fonts" },
  { id: "rendering", label: "Rendering" },
];

function Progress({ detail }: { detail: AnalysisDetail }): ReactNode {
  const index = STAGES.findIndex((stage) => stage.id === detail.stage);
  const percent = Math.max(2, Math.round(detail.progress * 100));
  return (
    <div className="panel p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <StatusPill status={detail.status} />
          <span className="text-sm font-medium text-ink-700">
            {index >= 0 ? STAGES[index].label : detail.stage}
          </span>
        </div>
        <span className="font-mono text-xs text-ink-500">{percent}%</span>
      </div>
      <div className="mt-3 h-2 overflow-hidden rounded-full bg-paper-200" role="progressbar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}>
        <div
          className={`h-full rounded-full transition-[width] duration-500 ${detail.status === "running" ? "bg-ember-600" : "bg-ink-400"}`}
          style={{ width: `${percent}%` }}
        />
      </div>
      <p className="mt-3 text-xs leading-5 text-ink-500">
        {detail.status === "queued"
          ? "Waiting for the local worker. The page refreshes automatically."
          : detail.cancel_requested
            ? "Cancellation requested. The worker checks between stages."
            : "The worker is processing this document. The page refreshes automatically; you can also leave and come back."}
      </p>
    </div>
  );
}

export function AnalysisView({ id }: { id: string }): ReactNode {
  const router = useRouter();
  const [detail, setDetail] = useState<AnalysisDetail | null>(null);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<Tab>("overview");
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      try {
        const next = await getAnalysis(id);
        if (stopped) return;
        setDetail(next);
        setLoadError(null);
        if (next.status === "queued" || next.status === "running") {
          timer = setTimeout(() => void tick(), 1500);
        }
      } catch (caught) {
        if (stopped) return;
        setLoadError(caught instanceof ApiError ? caught : new ApiError(0, "network_error", "Could not reach the SCRIPTGUARD API."));
      }
    };
    void tick();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
    };
  }, [id, refreshKey]);

  async function refresh() {
    setBusy(true);
    setActionError(null);
    try {
      const next = await getAnalysis(id);
      setDetail(next);
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : "Refresh failed.");
    } finally {
      setBusy(false);
    }
  }

  async function cancel() {
    setBusy(true);
    setActionError(null);
    try {
      const next = await fetchJson<AnalysisDetail>(`/api/analyses/${encodeURIComponent(id)}/cancel`, { method: "POST" });
      setDetail(next);
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : "Cancellation failed.");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!window.confirm("Delete this analysis, its inputs, report, and rendered artifacts? This cannot be undone.")) return;
    setBusy(true);
    setActionError(null);
    try {
      await fetchJson<void>(`/api/analyses/${encodeURIComponent(id)}`, { method: "DELETE" });
      router.push("/analyses");
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : "Delete failed.");
      setBusy(false);
    }
  }

  if (loadError) {
    return (
      <div className="mx-auto max-w-xl space-y-4">
        <BackLink href="/analyses">History</BackLink>
        <div role="alert" className="panel p-6">
          <p className="font-mono text-[11px] font-semibold uppercase tracking-wide text-clay-600">{loadError.code}</p>
          <h1 className="mt-2 font-display text-xl font-bold text-ink-900">
            {loadError.status === 404 ? "Analysis not found" : "Could not load the analysis"}
          </h1>
          <p className="mt-2 text-sm leading-6 text-ink-600">{loadError.message}</p>
          <div className="mt-4 flex gap-2">
            <button type="button" onClick={() => setRefreshKey((value) => value + 1)} className="btn-primary">
              Retry
            </button>
            <Link href="/analyses" className="btn-ghost">
              Back to history
            </Link>
          </div>
        </div>
      </div>
    );
  }

  if (!detail) {
    return (
      <div className="space-y-4">
        <BackLink href="/analyses">History</BackLink>
        <div className="panel animate-pulse p-8">
          <div className="h-5 w-1/3 rounded bg-paper-200" />
          <div className="mt-3 h-3 w-2/3 rounded bg-paper-200" />
          <div className="mt-6 h-24 rounded bg-paper-200/70" />
        </div>
      </div>
    );
  }

  const active = detail.status === "queued" || detail.status === "running";
  const report = detail.report;
  const failed = detail.status === "failed";
  const cancelled = detail.status === "cancelled";

  return (
    <div className="space-y-5">
      <div>
        <BackLink href="/analyses">History</BackLink>
        <div className="mt-3 flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="truncate font-display text-2xl font-bold tracking-tight text-ink-900 sm:text-3xl">{detail.primary.filename}</h1>
              <StatusPill status={detail.status} />
              {detail.summary.status ? <StatusPill status={detail.summary.status} /> : null}
            </div>
            <p className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-ink-500">
              <span className="font-mono">{detail.id}</span>
              <span>·</span>
              <span className="chip">{detail.primary.format}</span>
              <span>·</span>
              <span>Created {formatDateTime(detail.created_at)}</span>
              {detail.summary.needs_ocr ? (
                <span className="rounded border border-ember-500/40 bg-ember-50 px-1.5 py-0.5 font-mono text-[10px] text-ember-700">
                  OCR required
                </span>
              ) : null}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {active ? (
              <button type="button" onClick={() => void cancel()} disabled={busy || detail.cancel_requested} className="btn-danger">
                {detail.cancel_requested ? "Cancelling…" : "Cancel"}
              </button>
            ) : (
              <button type="button" onClick={() => void refresh()} disabled={busy} className="btn-ghost">
                Refresh
              </button>
            )}
            {detail.status === "completed" ? (
              <>
                <a href={`${detail.links.report_json}&download=true`} className="btn-primary">
                  JSON report
                </a>
                <a href={`${detail.links.report_html}&download=true`} className="btn-ghost">
                  HTML
                </a>
                <a href={`${detail.links.report_summary}&download=true`} className="btn-ghost">
                  Summary
                </a>
              </>
            ) : null}
            <button type="button" onClick={() => void remove()} disabled={busy} className="btn-ghost text-clay-600">
              Delete
            </button>
          </div>
        </div>
      </div>

      {actionError ? (
        <div role="alert" className="rounded-lg border border-clay-500/40 bg-clay-50 p-3 text-sm text-clay-600">
          {actionError}
        </div>
      ) : null}

      {active ? <Progress detail={detail} /> : null}

      {failed ? (
        <div className="space-y-4">
          <div role="alert" className="panel border-clay-500/40 bg-clay-50/70 p-5">
            <p className="font-mono text-[11px] font-semibold uppercase tracking-wide text-clay-600">
              {detail.error?.code ?? "analysis_failed"}
            </p>
            <h2 className="mt-2 font-display text-xl font-bold text-ink-900">This analysis failed</h2>
            <p className="mt-2 text-sm leading-6 text-ink-700">{detail.error?.message ?? "The worker failed before a report was written."}</p>
            {detail.error?.details && Object.keys(detail.error.details).length ? (
              <pre className="mt-3 overflow-auto rounded border border-clay-500/30 bg-paper-50 p-3 font-mono text-xs text-ink-600">
                {JSON.stringify(detail.error.details, null, 2)}
              </pre>
            ) : null}
            <p className="mt-3 text-xs text-ink-500">
              Inputs are cleaned up after a failed run. Re-upload a corrected file to try again.
            </p>
          </div>
          <InputSummary detail={detail} />
        </div>
      ) : cancelled ? (
        <div className="panel p-6">
          <h2 className="font-display text-xl font-bold text-ink-900">Analysis cancelled</h2>
          <p className="mt-2 text-sm leading-6 text-ink-600">
            The run stopped before a report was written. Inputs were removed. Start a new inspection to try again.
          </p>
          <Link href="/upload" className="btn-accent mt-4">
            New inspection
          </Link>
        </div>
      ) : report ? (
        <div className="space-y-5">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard label="Verdict" value={<StatusPill status={report.status} />} hint={report.complete ? "All required checks ran" : "Incomplete: a required check did not run"} />
            <StatCard label="Findings" value={report.findings.length} />
            <StatCard label="Text characters" value={report.extraction.text_char_count.toLocaleString()} />
            <StatCard label="Generated" value={<span className="text-sm">{formatDateTime(report.generated_at)}</span>} hint={`${report.engine.name} ${report.engine.version} · ${report.schema_version}`} />
          </div>

          <div className="overflow-x-auto border-b border-paper-300">
            <div className="flex min-w-max gap-1" role="tablist" aria-label="Report sections">
              {TABS.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={tab === item.id}
                  onClick={() => setTab(item.id)}
                  className={`tab ${tab === item.id ? "tab-active" : ""}`}
                >
                  {item.label}
                  {item.id === "overview" && report.findings.length ? (
                    <span className="ml-1.5 rounded bg-clay-50 px-1.5 py-0.5 font-mono text-[10px] text-clay-600">
                      {report.findings.length}
                    </span>
                  ) : null}
                </button>
              ))}
            </div>
          </div>

          {tab === "overview" ? <OverviewPanel report={report} /> : null}
          {tab === "text" ? <TextPanel detail={detail} report={report} /> : null}
          {tab === "unicode" ? <UnicodePanel unicode={report.unicode} /> : null}
          {tab === "shaping" ? <ShapingPanel shaping={report.shaping} /> : null}
          {tab === "pdf" ? <PdfPanel pdf={report.pdf} /> : null}
          {tab === "rendering" ? <RenderingPanel detail={detail} rendering={report.rendering} /> : null}

          <InputSummary detail={detail} />
        </div>
      ) : (
        <div className="panel p-6 text-sm text-ink-500">No report is attached to this analysis.</div>
      )}
    </div>
  );
}
