"use client";

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { ApiError, DEFAULT_SETTINGS, fetchJson, parseApiError, type Settings } from "@/lib/api";
import { PageHeader } from "@/components/ui";

type Field = {
  key: keyof Settings;
  label: string;
  hint: string;
  min: number;
  max: number;
  step: number;
  unit: string;
};

const FIELDS: Field[] = [
  {
    key: "max_upload_mb",
    label: "Maximum upload size",
    hint: "Per-file ceiling applied before anything is queued or written to disk.",
    min: 1,
    max: 100,
    step: 1,
    unit: "MB",
  },
  {
    key: "render_dpi",
    label: "Render DPI",
    hint: "Rasterization resolution for page previews and reference comparison.",
    min: 48,
    max: 200,
    step: 1,
    unit: "DPI",
  },
  {
    key: "timeout_seconds",
    label: "Processing timeout",
    hint: "Wall-clock budget for one analysis. The worker checks the budget between stages.",
    min: 5,
    max: 600,
    step: 5,
    unit: "s",
  },
  {
    key: "max_preview_pages",
    label: "Preview page cap",
    hint: "Maximum number of pages rasterized and stored per analysis.",
    min: 1,
    max: 50,
    step: 1,
    unit: "pages",
  },
  {
    key: "reference_diff_threshold",
    label: "Reference difference threshold",
    hint: "Share of changed pixels above which a reference comparison warns. 0.02 means 2%.",
    min: 0,
    max: 1,
    step: 0.001,
    unit: "ratio",
  },
];

export default function SettingsPage(): ReactNode {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  useEffect(() => {
    let stopped = false;
    fetchJson<Settings>("/api/settings")
      .then((body) => {
        if (stopped) return;
        setSettings(body);
        setDraft(Object.fromEntries(FIELDS.map((field) => [field.key, String(body[field.key])])));
      })
      .catch((caught) => {
        if (stopped) return;
        setError(caught instanceof Error ? caught.message : "Could not load settings.");
      });
    return () => {
      stopped = true;
    };
  }, []);

  function update(key: keyof Settings, value: string) {
    setDraft((current) => ({ ...current, [key]: value }));
    setSaved(null);
  }

  async function save() {
    if (!settings) return;
    setBusy(true);
    setError(null);
    setSaved(null);
    const next: Settings = { ...settings };
    for (const field of FIELDS) {
      const raw = draft[field.key] ?? "";
      const parsed = field.step < 1 ? Number.parseFloat(raw) : Number.parseInt(raw, 10);
      if (!Number.isFinite(parsed)) {
        setError(`${field.label} must be a number.`);
        setBusy(false);
        return;
      }
      if (parsed < field.min || parsed > field.max) {
        setError(`${field.label} must be between ${field.min} and ${field.max}.`);
        setBusy(false);
        return;
      }
      (next as unknown as Record<string, number>)[field.key] = parsed;
    }
    try {
      const response = await fetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(next),
      });
      if (!response.ok) {
        const apiError = await parseApiError(response);
        setError(apiError.message);
        return;
      }
      const body = (await response.json()) as Settings;
      setSettings(body);
      setDraft(Object.fromEntries(FIELDS.map((field) => [field.key, String(body[field.key])])));
      setSaved("Settings saved. New analyses use these values immediately.");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not reach the local SCRIPTGUARD API.");
    } finally {
      setBusy(false);
    }
  }

  function resetDefaults() {
    setDraft(Object.fromEntries(FIELDS.map((field) => [field.key, String(DEFAULT_SETTINGS[field.key])])));
    setSaved(null);
    setError(null);
  }

  function resetCurrent() {
    if (!settings) return;
    setDraft(Object.fromEntries(FIELDS.map((field) => [field.key, String(settings[field.key])])));
    setSaved(null);
    setError(null);
  }

  return (
    <div className="max-w-4xl">
      <PageHeader
        eyebrow="Settings"
        title="Bounds for the local worker"
        description="These values are stored in the local SQLite database and applied to every new analysis. Existing reports keep the settings they ran with."
      />

      {error ? (
        <div role="alert" className="mb-4 rounded-lg border border-clay-500/40 bg-clay-50 p-4 text-sm text-clay-600">
          {error}
        </div>
      ) : null}
      {saved ? (
        <div role="status" className="mb-4 rounded-lg border border-jade-500/40 bg-jade-50 p-4 text-sm text-jade-700">
          {saved}
        </div>
      ) : null}

      {!settings && !error ? (
        <div className="panel p-8 text-sm text-ink-500">Loading settings…</div>
      ) : settings ? (
        <form
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
          className="space-y-5"
        >
          <div className="panel divide-y divide-paper-200">
            {FIELDS.map((field) => (
              <div key={field.key} className="grid gap-3 p-5 sm:grid-cols-[1fr_11rem] sm:items-start">
                <div>
                  <label htmlFor={field.key} className="text-sm font-semibold text-ink-800">
                    {field.label}
                  </label>
                  <p className="mt-1 text-xs leading-5 text-ink-500">{field.hint}</p>
                  <p className="mt-1 font-mono text-[10px] uppercase tracking-wide text-ink-400">
                    {field.min}–{field.max} {field.unit}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <input
                    id={field.key}
                    name={field.key}
                    type="number"
                    inputMode="decimal"
                    min={field.min}
                    max={field.max}
                    step={field.step}
                    value={draft[field.key] ?? ""}
                    onChange={(event) => update(field.key, event.target.value)}
                    className="input text-right font-mono tabular-nums"
                  />
                  <span className="w-12 shrink-0 text-xs text-ink-400">{field.unit}</span>
                </div>
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button type="submit" disabled={busy} className="btn-accent">
              {busy ? "Saving…" : "Save settings"}
            </button>
            <button type="button" onClick={resetCurrent} disabled={busy} className="btn-ghost">
              Revert changes
            </button>
            <button type="button" onClick={resetDefaults} disabled={busy} className="btn-ghost">
              Load defaults
            </button>
            <span className="ml-auto text-xs text-ink-400">
              Environment overrides only apply when no saved row exists.
            </span>
          </div>
        </form>
      ) : null}

      <section className="panel-flat mt-6 p-5">
        <h2 className="text-sm font-semibold text-ink-800">Where these live</h2>
        <p className="mt-2 text-xs leading-5 text-ink-500">
          Settings are one row in <span className="font-mono">data/scriptguard.sqlite3</span>. The API exposes them at{" "}
          <span className="font-mono">GET /api/settings</span> and <span className="font-mono">PUT /api/settings</span>. Invalid
          or out-of-range values are rejected with a structured error and never partially applied.
        </p>
      </section>
    </div>
  );
}
