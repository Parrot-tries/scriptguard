"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import type { ChangeEvent, FormEvent, ReactNode } from "react";
import { ApiError, formatBytes, parseApiError, type Settings } from "@/lib/api";

type Role = "primary" | "rendered_pdf" | "reference_document" | "reference_image";

const PICKERS: { role: Role; label: string; hint: string; accept: string; required?: boolean }[] = [
  {
    role: "primary",
    label: "Primary document",
    hint: "TXT, DOCX, HTML, or PDF. This is the document whose integrity you are checking.",
    accept: ".txt,.text,.docx,.html,.htm,.pdf",
    required: true,
  },
  {
    role: "rendered_pdf",
    label: "Exported PDF",
    hint: "Required pair for a TXT, DOCX, or HTML primary. The PDF must already exist — SCRIPTGUARD does not generate one.",
    accept: ".pdf",
  },
  {
    role: "reference_document",
    label: "Reference source",
    hint: "Optional for a PDF primary: the authored TXT, DOCX, or HTML that the PDF should reproduce.",
    accept: ".txt,.text,.docx,.html,.htm",
  },
  {
    role: "reference_image",
    label: "Reference page image",
    hint: "Optional PNG or JPEG of the expected first page. Requires a PDF to render and compare.",
    accept: ".png,.jpg,.jpeg",
  },
];

const FORMAT_HINTS: Record<string, string> = {
  txt: "TXT source selected — add the exported PDF to compare the text layer.",
  html: "HTML source selected — add the exported PDF to compare the text layer.",
  docx: "DOCX source selected — add the exported PDF to compare the text layer.",
  pdf: "PDF primary selected — optionally add the authored source and a reference page image.",
};

function extension(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot + 1).toLowerCase() : "";
}

function prettyRole(role: Role): string {
  return PICKERS.find((picker) => picker.role === role)?.label ?? role;
}

export function UploadForm(): ReactNode {
  const router = useRouter();
  const [files, setFiles] = useState<Record<Role, File | null>>({
    primary: null,
    rendered_pdf: null,
    reference_document: null,
    reference_image: null,
  });
  const [settings, setSettings] = useState<Settings | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ code: string; message: string; details?: unknown } | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/settings", { cache: "no-store" })
      .then((response) => (response.ok ? response.json() : null))
      .then((body: Settings | null) => {
        if (!cancelled && body) setSettings(body);
      })
      .catch(() => {
        // The upload request will surface a useful error if the API is down.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const primaryFormat = files.primary ? extension(files.primary.name) : "";
  const primaryIsPdf = primaryFormat === "pdf";
  const hasPrimary = files.primary !== null;

  const visibleRoles: Role[] = hasPrimary
    ? primaryIsPdf
      ? ["primary", "reference_document", "reference_image"]
      : ["primary", "rendered_pdf", "reference_image"]
    : ["primary"];

  function updateFile(role: Role, event: ChangeEvent<HTMLInputElement>) {
    const next = event.target.files?.[0] ?? null;
    setError(null);
    setFiles((current) => {
      const nextFiles = { ...current, [role]: next };
      if (role === "primary") {
        if (next && extension(next.name) === "pdf") {
          nextFiles.rendered_pdf = null;
        } else {
          nextFiles.reference_document = null;
        }
      }
      return nextFiles;
    });
  }

  function clientValidation(): string | null {
    if (!files.primary) return "Choose a primary document first.";
    const format = extension(files.primary.name);
    if (!["txt", "text", "docx", "html", "htm", "pdf"].includes(format)) {
      return "The primary document must be TXT, DOCX, HTML, or PDF.";
    }
    if (format !== "pdf" && !files.rendered_pdf) {
      return "A TXT, DOCX, or HTML primary needs its exported PDF to compare against.";
    }
    if (format === "pdf" && files.rendered_pdf) {
      return "A PDF primary cannot take a second PDF as rendered_pdf. Use the reference source field instead.";
    }
    if (files.rendered_pdf && extension(files.rendered_pdf.name) !== "pdf") {
      return "The exported PDF must be a .pdf file.";
    }
    if (
      files.reference_document &&
      !["txt", "text", "docx", "html", "htm"].includes(extension(files.reference_document.name))
    ) {
      return "The reference source must be TXT, DOCX, or HTML.";
    }
    if (files.reference_image && !["png", "jpg", "jpeg"].includes(extension(files.reference_image.name))) {
      return "The reference page image must be a PNG or JPEG.";
    }
    if (settings) {
      const limit = settings.max_upload_mb * 1024 * 1024;
      for (const role of visibleRoles) {
        const file = files[role];
        if (file && file.size > limit) {
          return `${prettyRole(role)} is ${formatBytes(file.size)}; the current limit is ${settings.max_upload_mb} MB.`;
        }
      }
    }
    return null;
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const problem = clientValidation();
    if (problem) {
      setError({ code: "invalid_submission", message: problem });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      (Object.keys(files) as Role[]).forEach((role) => {
        const file = files[role];
        if (file && visibleRoles.includes(role)) {
          // The API names the primary multipart field `document`.
          form.append(role === "primary" ? "document" : role, file);
        }
      });
      const response = await fetch("/api/analyses", { method: "POST", body: form });
      if (!response.ok) {
        const apiError = await parseApiError(response);
        setError({ code: apiError.code, message: apiError.message, details: apiError.details });
        return;
      }
      const body = (await response.json()) as { id: string };
      router.push(`/analyses/${body.id}`);
    } catch (caught) {
      if (caught instanceof ApiError) {
        setError({ code: caught.code, message: caught.message, details: caught.details });
      } else {
        setError({ code: "network_error", message: "Could not reach the local SCRIPTGUARD API. Is it running on port 8901?" });
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-6 lg:grid-cols-[1.25fr_0.75fr]">
      <div className="space-y-4">
        {visibleRoles.map((role) => {
          const picker = PICKERS.find((item) => item.role === role);
          if (!picker) return null;
          const file = files[role];
          return (
            <label
              key={role}
              className="block cursor-pointer rounded-lg border border-dashed border-paper-400 bg-paper-50/80 p-4 transition-colors hover:border-ember-500/70 hover:bg-paper-100/70"
            >
              <span className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-sm font-semibold text-ink-800">
                  {picker.label}
                  {picker.required ? <span className="ml-1 text-clay-500">*</span> : null}
                </span>
                <span className="font-mono text-[11px] uppercase tracking-wide text-ink-400">
                  {role === "primary" ? "document" : role}
                </span>
              </span>
              <span className="mt-1 block text-xs leading-5 text-ink-500">{picker.hint}</span>
              <input
                type="file"
                accept={picker.accept}
                onChange={(event) => updateFile(role, event)}
                className="mt-3 block w-full text-sm text-ink-600 file:mr-3 file:rounded-md file:border-0 file:bg-ink-900 file:px-3 file:py-2 file:text-xs file:font-semibold file:text-paper-50 hover:file:bg-ink-700"
              />
              {file ? (
                <span className="mt-2 flex items-center gap-2 text-xs text-jade-700">
                  <span className="chip border-jade-500/40 bg-jade-50 text-jade-700">{extension(file.name) || "file"}</span>
                  <span className="truncate font-medium">{file.name}</span>
                  <span className="text-ink-400">{formatBytes(file.size)}</span>
                </span>
              ) : null}
            </label>
          );
        })}

        {error ? (
          <div role="alert" className="rounded-lg border border-clay-500/40 bg-clay-50 p-4 text-sm text-clay-600">
            <p className="font-mono text-[11px] font-semibold uppercase tracking-wide">{error.code}</p>
            <p className="mt-1 leading-6">{error.message}</p>
            {Array.isArray((error.details as { issues?: unknown })?.issues) ? (
              <ul className="mt-2 space-y-1 text-xs">
                {((error.details as { issues: { loc?: string[]; msg?: string }[] }).issues).slice(0, 6).map((issue, index) => (
                  <li key={index} className="font-mono">
                    {(issue.loc ?? []).join(".") || "request"}: {issue.msg}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}

        <div className="flex flex-wrap items-center gap-3 pt-1">
          <button type="submit" disabled={busy} className="btn-accent px-5 py-2.5">
            {busy ? "Uploading…" : "Start inspection"}
          </button>
          <Link href="/analyses" className="btn-ghost">
            Cancel
          </Link>
          <span className="text-xs text-ink-400">
            {settings ? `Upload limit ${settings.max_upload_mb} MB per file · ${settings.timeout_seconds}s processing budget` : "Reading service settings…"}
          </span>
        </div>
      </div>

      <aside className="space-y-4">
        <div className="panel p-5">
          <h2 className="font-display text-lg font-semibold text-ink-900">Pairing rules</h2>
          <ul className="mt-3 space-y-2.5 text-sm leading-6 text-ink-600">
            <li>
              <span className="font-semibold text-ink-800">TXT / DOCX / HTML</span> — pair with the <em>exported PDF</em>. Add a
              reference image to check the rendered first page.
            </li>
            <li>
              <span className="font-semibold text-ink-800">PDF</span> — optionally pair with the <em>authored source</em> and a
              reference image. A second PDF is not accepted as a source.
            </li>
            <li>
              A <span className="font-semibold text-ink-800">reference image</span> always needs a PDF to render.
            </li>
          </ul>
          {primaryFormat && FORMAT_HINTS[primaryFormat] ? (
            <p className="mt-4 rounded-md border border-ember-500/30 bg-ember-50 px-3 py-2 text-xs leading-5 text-ember-700">
              {FORMAT_HINTS[primaryFormat]}
            </p>
          ) : null}
        </div>
        <div className="panel-flat p-5">
          <h2 className="text-sm font-semibold text-ink-800">What happens next</h2>
          <p className="mt-2 text-xs leading-5 text-ink-500">
            The upload is validated before it is queued. A background worker runs extraction, Unicode analysis, shaping,
            PDF inspection, comparison, and rasterization. You can leave the page; results stay in history.
          </p>
          <p className="mt-2 text-xs leading-5 text-ink-500">
            Scanned PDFs are detected but not OCR'd. Reports mark unsupported checks as <span className="font-mono">NOT TESTED</span>.
          </p>
        </div>
      </aside>
    </form>
  );
}
