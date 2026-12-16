import Link from "next/link";
import type { ReactNode } from "react";
import { PageHeader } from "@/components/ui";

const endpoints: [string, string, string][] = [
  ["GET", "/api/health", "Service, database, and worker status."],
  ["GET", "/api/settings", "Active analysis settings."],
  ["PUT", "/api/settings", "Update bounded analysis settings."],
  ["POST", "/api/analyses", "Multipart upload. Returns 202 and a Location header."],
  ["GET", "/api/analyses", "Paginated history. Filters: status, limit, offset."],
  ["GET", "/api/analyses/{id}", "State, report, extracted texts, and preview links."],
  ["POST", "/api/analyses/{id}/cancel", "Cancel a queued or running analysis."],
  ["DELETE", "/api/analyses/{id}", "Delete the record, inputs, report, and artifacts."],
  ["GET", "/api/analyses/{id}/report?format=json", "Download the complete JSON report."],
  ["GET", "/api/analyses/{id}/report?format=html", "Download a standalone HTML report."],
  ["GET", "/api/analyses/{id}/report?format=summary", "Download the plain-text summary."],
  ["GET", "/api/analyses/{id}/pages/{name}", "Rendered page or diff overlay PNG."],
  ["POST", "/api/compare", "Compare two texts directly without persisting a job."],
];

const exitCodes: [string, string][] = [
  ["0", "PASS — publish."],
  ["1", "FAIL — block the artifact."],
  ["2", "WARNING — review before publishing."],
  ["3", "NOT_TESTED — required coverage is missing."],
  ["64", "Usage error."],
  ["65", "Input or data error."],
  ["70", "Internal error."],
];

const checks: [string, string, string][] = [
  ["extraction", "required", "Which extractor ran, encoding, and whether OCR would be needed."],
  ["unicode", "required", "Normalization form, replacement characters, controls, script distribution."],
  ["shaping", "required", "HarfBuzz cluster shaping against bundled Devanagari-capable fonts."],
  ["pdf_structure", "required", "Page count, geometry, encryption, metadata, text-layer presence."],
  ["pdf_fonts", "required", "Embedded programs, cmap coverage, flags, and the code points each font drew."],
  ["pdf_text", "required", "Whether the text layer is readable and consistent page to page."],
  ["comparison", "required when pair supplied", "Code-point and grapheme diffs between source and PDF text."],
  ["rendering", "required when a PDF is present", "Page rasterization at the configured DPI."],
  ["visual_regression", "optional", "Changed-pixel ratio against a supplied reference image."],
];

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }): ReactNode {
  return (
    <section id={id} className="scroll-mt-24">
      <h2 className="font-display text-2xl font-bold tracking-tight text-ink-900">{title}</h2>
      <div className="mt-3 space-y-3 text-sm leading-6 text-ink-600">{children}</div>
    </section>
  );
}

export const metadata = { title: "Documentation" };

export default function DocsPage(): ReactNode {
  return (
    <div className="max-w-4xl">
      <PageHeader
        eyebrow="Documentation"
        title="How SCRIPTGUARD reaches a verdict"
        description="A deterministic pipeline, explicit coverage rules, and reports that state what did not run. Nothing here is inferred from a language model."
      />

      <nav aria-label="On this page" className="panel-flat mb-8 flex flex-wrap gap-x-5 gap-y-2 p-4 text-sm">
        {[
          ["pairing", "Pairing inputs"],
          ["checks", "Checks and precedence"],
          ["cli", "CLI"],
          ["api", "HTTP API"],
          ["limits", "Known limits"],
          ["data", "Local data"],
        ].map(([id, label]) => (
          <a key={id} href={`#${id}`} className="font-medium text-jade-700 hover:underline">
            {label}
          </a>
        ))}
      </nav>

      <div className="space-y-10">
        <Section id="pairing" title="Pairing inputs">
          <p>Every analysis has exactly one primary document. The other roles are optional but constrained:</p>
          <ul className="list-disc space-y-1.5 pl-5">
            <li>
              <span className="font-semibold text-ink-800">TXT, DOCX, or HTML primary</span> may take an exported{" "}
              <span className="font-mono">rendered_pdf</span> and an optional <span className="font-mono">reference_image</span>.
            </li>
            <li>
              <span className="font-semibold text-ink-800">PDF primary</span> may take an authored{" "}
              <span className="font-mono">reference_document</span> and an optional{" "}
              <span className="font-mono">reference_image</span>.
            </li>
            <li>A reference image requires a PDF to render. A second PDF is never accepted as a source.</li>
          </ul>
          <p>
            The API validates roles before any directory is created. Invalid combinations return a structured{" "}
            <span className="font-mono">validation_error</span> rather than failing mid-run.
          </p>
        </Section>

        <Section id="checks" title="Checks and precedence">
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Check</th>
                  <th>Requirement</th>
                  <th>What the evidence covers</th>
                </tr>
              </thead>
              <tbody>
                {checks.map(([id, requirement, detail]) => (
                  <tr key={id}>
                    <td className="font-mono text-xs font-semibold text-ink-800">{id}</td>
                    <td className="text-xs text-ink-500">{requirement}</td>
                    <td>{detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            Overall status is the maximum of the checks: <span className="font-mono">FAIL</span> &gt;{" "}
            <span className="font-mono">WARNING</span> &gt; a required <span className="font-mono">NOT_TESTED</span> &gt;{" "}
            <span className="font-mono">PASS</span>. An optional visual warning raises the report to{" "}
            <span className="font-mono">WARNING</span> but never makes it incomplete.
          </p>
          <p>
            <span className="font-mono">NOT TESTED</span> is a first-class result. A scanned PDF without a text layer is
            detected, reported as needing OCR, and left unread — SCRIPTGUARD never guesses at the characters.
          </p>
        </Section>

        <Section id="cli" title="CLI">
          <pre className="code-block">{`scriptguard inspect source.txt \\
  --rendered-pdf exported.pdf \\
  --reference-image proof.png \\
  --out artifacts \\
  --format json

scriptguard compare authored.txt extracted.txt --normalization-aware
scriptguard fonts exported.pdf
scriptguard report source.txt -o summary.txt
scriptguard version --json`}</pre>
          <p>
            <span className="font-mono">--out</span> stores page previews and diff overlays. Without it, previews are written
            to a temporary directory and discarded. <span className="font-mono">--format</span> selects{" "}
            <span className="font-mono">summary</span>, <span className="font-mono">json</span>, or{" "}
            <span className="font-mono">html</span>.
          </p>
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Exit</th>
                  <th>Meaning</th>
                </tr>
              </thead>
              <tbody>
                {exitCodes.map(([code, meaning]) => (
                  <tr key={code}>
                    <td className="font-mono text-xs font-semibold">{code}</td>
                    <td>{meaning}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>

        <Section id="api" title="HTTP API">
          <p>
            The local API listens on <span className="font-mono">127.0.0.1:8901</span>. The web app proxies{" "}
            <span className="font-mono">/api/*</span> to it, so the browser only talks to one origin. Interactive docs are
            served at <a className="link" href="/api/docs">/api/docs</a>.
          </p>
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Method</th>
                  <th>Path</th>
                  <th>Purpose</th>
                </tr>
              </thead>
              <tbody>
                {endpoints.map(([method, path, purpose]) => (
                  <tr key={`${method}-${path}`}>
                    <td className="font-mono text-xs font-semibold">{method}</td>
                    <td className="font-mono text-xs">{path}</td>
                    <td>{purpose}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>Errors share one envelope:</p>
          <pre className="code-block">{`{
  "error": {
    "code": "validation_error",
    "message": "primary must be TXT, DOCX, HTML, or PDF",
    "details": {}
  }
}`}</pre>
        </Section>

        <Section id="limits" title="Known limits">
          <ul className="list-disc space-y-1.5 pl-5">
            <li>No OCR. Image-only PDFs are reported, not read.</li>
            <li>No PDF generation. The exported PDF must be supplied.</li>
            <li>No semantic equivalence. Comparison is exact code point and grapheme matching.</li>
            <li>Shaping shapes clusters independently; it is a diagnostic, not a paragraph layout engine.</li>
            <li>Visual comparison checks the first page only, at the configured DPI.</li>
            <li>Single-user, local-first. There is no account system or remote storage.</li>
          </ul>
        </Section>

        <Section id="data" title="Local data">
          <p>
            One SQLite database plus a per-analysis directory under{" "}
            <span className="font-mono">data/jobs/</span>. Uploads are written under fixed internal filenames after
            validation, deleted when the run finishes, and removed again when the analysis is deleted or fails. Page
            artifacts are limited to <span className="font-mono">page-NNN.png</span> and{" "}
            <span className="font-mono">diff-page-NNN.png</span>.
          </p>
          <p>
            Reports embed the engine version, the input fingerprints, and the settings used, so a report can be audited
            without re-running the job.
          </p>
        </Section>

        <div className="flex flex-wrap gap-3 border-t border-paper-300 pt-6">
          <Link href="/upload" className="btn-accent">
            Run an inspection
          </Link>
          <Link href="/settings" className="btn-ghost">
            Adjust settings
          </Link>
        </div>
      </div>
    </div>
  );
}
