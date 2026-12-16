import Link from "next/link";
import type { ReactNode } from "react";

const checks = [
  {
    title: "Extraction fidelity",
    body: "Compares the authored TXT, DOCX, or HTML against the text layer your exported PDF actually carries — codepoint by codepoint, with grapheme-level diffs.",
  },
  {
    title: "Unicode integrity",
    body: "Measures normalization form, replacement characters, bidi controls, invisible format characters, combining marks, and script distribution.",
  },
  {
    title: "Devanagari shaping",
    body: "Runs HarfBuzz over real clusters with bundled Noto fonts: conjuncts, matras, viramas, ZWJ/ZWNJ, missing glyphs, and cluster glyph counts.",
  },
  {
    title: "PDF structure & fonts",
    body: "Reads page geometry, text layers, embedded font programs, cmaps, embedding flags, and the codepoints each font was actually asked to draw.",
  },
  {
    title: "Rendered pages",
    body: "Rasterizes page previews at a controlled DPI, records dimensions, and flags text that sits outside the page rectangle.",
  },
  {
    title: "Reference comparison",
    body: "Diffs a rendered page against a supplied reference PNG or JPEG, with a configurable changed-pixel threshold and a highlighted diff image.",
  },
];

const limits = [
  "No OCR. Scanned PDFs are reported as needing OCR and left unread.",
  "No PDF generation. Supply the exported PDF explicitly; SCRIPTGUARD never fabricates one.",
  "No semantic or paraphrase equivalence. Comparison is exact at codepoint and grapheme level.",
  "No AI verdicts, confidence theatre, or synthetic benchmark numbers.",
];

export default function HomePage(): ReactNode {
  return (
    <div className="space-y-14">
      <section className="grid gap-10 lg:grid-cols-[1.15fr_0.85fr] lg:items-center">
        <div>
          <p className="eyebrow mb-3">Multilingual publishing QA</p>
          <h1 className="font-display text-4xl font-bold leading-[1.08] tracking-tight text-ink-900 sm:text-5xl">
            Every character matters.
            <span className="block text-ember-700">Especially the ones you cannot see.</span>
          </h1>
          <p className="mt-5 max-w-2xl text-base leading-7 text-ink-600">
            SCRIPTGUARD verifies what a document actually contains after export: the codepoints in the text layer, the
            clusters a shaper can form, the fonts embedded in the PDF, and whether the rendered page still matches the
            source you signed off on.
          </p>
          <div className="mt-7 flex flex-wrap items-center gap-3">
            <Link href="/upload" className="btn-accent px-5 py-2.5">
              Run an inspection
            </Link>
            <Link href="/overview" className="btn-ghost px-5 py-2.5">
              Open the workspace
            </Link>
            <Link href="/docs" className="text-sm font-medium text-ink-500 underline decoration-paper-400 underline-offset-4 hover:text-ink-800">
              How it works
            </Link>
          </div>
          <dl className="mt-9 grid max-w-xl grid-cols-3 gap-4 border-t border-paper-300 pt-5 text-sm">
            <div>
              <dt className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-400">Formats</dt>
              <dd className="mt-1 font-display text-lg font-semibold text-ink-800">TXT · DOCX · HTML · PDF</dd>
            </div>
            <div>
              <dt className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-400">Verdicts</dt>
              <dd className="mt-1 font-display text-lg font-semibold text-ink-800">Evidence, not scores</dd>
            </div>
            <div>
              <dt className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-400">Runtime</dt>
              <dd className="mt-1 font-display text-lg font-semibold text-ink-800">Local-first</dd>
            </div>
          </dl>
        </div>

        <div className="panel overflow-hidden">
          <div className="flex items-center justify-between border-b border-paper-300 bg-paper-100/80 px-4 py-3">
            <span className="font-mono text-[11px] uppercase tracking-[0.16em] text-ink-500">fixtures/pdf/nepali_altered.pdf</span>
            <span className="chip">scriptguard.report.v1</span>
          </div>
          <div className="space-y-0 divide-y divide-paper-200">
            {[
              ["unicode", "PASS", "NFC stable; no replacement characters"],
              ["shaping", "PASS", "Clusters shaped with Noto Sans Devanagari"],
              ["pdf_fonts", "PASS", "2 embedded Noto programs parsed"],
              ["comparison", "FAIL", "1 code point missing from the PDF text layer"],
              ["visual_regression", "NOT TESTED", "No reference image supplied"],
            ].map(([id, status, note]) => (
              <div key={id} className="flex items-start gap-3 px-4 py-3">
                <span
                  className={`mt-0.5 inline-flex min-w-[74px] justify-center rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                    status === "PASS"
                      ? "border-jade-500/40 bg-jade-50 text-jade-700"
                      : status === "FAIL"
                        ? "border-clay-500/45 bg-clay-50 text-clay-600"
                        : "border-ink-400/35 bg-paper-200 text-ink-600"
                  }`}
                >
                  {status}
                </span>
                <div className="min-w-0">
                  <p className="font-mono text-xs font-semibold text-ink-800">{id}</p>
                  <p className="mt-0.5 text-xs leading-5 text-ink-500">{note}</p>
                </div>
              </div>
            ))}
          </div>
          <div className="border-t border-paper-300 bg-paper-100/60 px-4 py-3 text-xs leading-5 text-ink-500">
            From the checked-in altered fixture. Deterministic pipeline; optional checks that cannot run are marked{" "}
            <span className="font-mono">NOT TESTED</span> — never guessed.
          </div>
        </div>
      </section>

      <section>
        <div className="mb-5 flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="eyebrow mb-2">What gets checked</p>
            <h2 className="font-display text-2xl font-bold tracking-tight text-ink-900">Six layers of evidence</h2>
          </div>
          <p className="max-w-md text-sm leading-6 text-ink-500">
            Each check returns a status, a human summary, and evidence you can inspect. Failures point at a check and a
            code, not at a vibe.
          </p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {checks.map((check, index) => (
            <article key={check.title} className="panel p-5">
              <span className="font-mono text-[11px] font-semibold text-ember-700">{String(index + 1).padStart(2, "0")}</span>
              <h3 className="mt-2 font-display text-lg font-semibold text-ink-900">{check.title}</h3>
              <p className="mt-2 text-sm leading-6 text-ink-600">{check.body}</p>
            </article>
          ))}
        </div>
      </section>

      <section aria-labelledby="reports-heading">
        <div className="mb-5 flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="eyebrow mb-2">Real reports</p>
            <h2 id="reports-heading" className="font-display text-2xl font-bold tracking-tight text-ink-900">
              The same pipeline, two outcomes
            </h2>
          </div>
          <p className="max-w-md text-sm leading-6 text-ink-500">
            Both reports come from the checked-in Nepali fixtures: one clean export, one with a single code point
            missing from the PDF text layer.
          </p>
        </div>
        <div className="grid gap-4 lg:grid-cols-2">
          <figure className="panel overflow-hidden">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src="/screenshots/report-clean.png"
              alt="SCRIPTGUARD report for the clean Nepali fixture showing PASS with eight of nine checks"
              width={1440}
              height={1000}
              loading="lazy"
              className="h-auto w-full border-b border-paper-300"
            />
            <figcaption className="px-4 py-3 text-xs leading-5 text-ink-500">
              Clean pair: PASS, 0 findings, 61 characters extracted and matched. The optional reference-image check is
              reported as not run, never guessed.
            </figcaption>
          </figure>
          <figure className="panel overflow-hidden">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src="/screenshots/report-altered.png"
              alt="SCRIPTGUARD report for the altered Nepali fixture showing FAIL with one finding in the comparison check"
              width={1440}
              height={1000}
              loading="lazy"
              className="h-auto w-full border-b border-paper-300"
            />
            <figcaption className="px-4 py-3 text-xs leading-5 text-ink-500">
              Altered pair: FAIL with one comparison finding. The report names the missing code point instead of
              describing a vague suspicion.
            </figcaption>
          </figure>
        </div>
      </section>

      <section className="grid gap-8 lg:grid-cols-[0.95fr_1.05fr]">
        <div>
          <p className="eyebrow mb-2">Scope, stated plainly</p>
          <h2 className="font-display text-2xl font-bold tracking-tight text-ink-900">What it will not pretend to do</h2>
          <p className="mt-3 max-w-xl text-sm leading-6 text-ink-600">
            A verification tool is only useful if its edges are visible. These limits are deliberate, documented, and
            repeated inside every report.
          </p>
        </div>
        <ul className="space-y-3">
          {limits.map((limit) => (
            <li key={limit} className="flex gap-3 rounded-lg border border-paper-300 bg-paper-50/80 px-4 py-3 text-sm leading-6 text-ink-700">
              <span aria-hidden="true" className="mt-1 h-2 w-2 shrink-0 rounded-full bg-ember-600" />
              {limit}
            </li>
          ))}
        </ul>
      </section>

      <section className="rounded-lg border border-ink-800 bg-ink-900 p-6 text-paper-100 sm:p-8">
        <div className="grid gap-6 lg:grid-cols-[1fr_1.1fr] lg:items-center">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-ember-300">Also available as a CLI</p>
            <h2 className="mt-2 font-display text-2xl font-bold tracking-tight">Script it, gate it, keep the evidence</h2>
            <p className="mt-3 max-w-md text-sm leading-6 text-paper-200/80">
              Run the same pipeline from CI with stable exit codes: <span className="font-mono">0 PASS</span>,{" "}
              <span className="font-mono">1 FAIL</span>, <span className="font-mono">2 WARNING</span>,{" "}
              <span className="font-mono">3 NOT TESTED</span>.
            </p>
          </div>
          <pre className="code-block border-ink-700 bg-ink-950 text-paper-200">{`scriptguard inspect source.txt \\
  --rendered-pdf exported.pdf \\
  --reference-image proof.png \\
  --out artifacts \\
  --format json

# exit 0 → publish, 1 → block, 2 → review, 3 → incomplete`}</pre>
        </div>
      </section>

      <section className="grid gap-4 sm:grid-cols-3">
        {[
          ["1. Supply the pair", "Pick the authored source and its exported PDF. Add a reference image to check the visual result."],
          ["2. Inspect the evidence", "Open the report tabs for Unicode, shaping, fonts, diffs, and page previews. Every finding is traceable."],
          ["3. Gate the release", "Download JSON, HTML, or a plain-text summary. Keep the report beside the artifact it verifies."],
        ].map(([title, body]) => (
          <div key={title} className="panel-flat p-5">
            <h3 className="font-display text-base font-semibold text-ink-900">{title}</h3>
            <p className="mt-2 text-sm leading-6 text-ink-600">{body}</p>
          </div>
        ))}
      </section>

      <section className="rounded-lg border border-ember-500/30 bg-ember-50/60 p-6 sm:p-8">
        <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="font-display text-2xl font-bold tracking-tight text-ink-900">Check the document you signed off on.</h2>
            <p className="mt-2 max-w-xl text-sm leading-6 text-ink-600">
              Runs locally, keeps the evidence, and reports every check it could not run. Open the workspace or read the
              source on GitHub.
            </p>
          </div>
          <div className="flex shrink-0 flex-wrap gap-3">
            <Link href="/overview" className="btn-accent px-5 py-2.5">
              Open the workspace
            </Link>
            <a
              href="https://github.com/Parrot-tries/scriptguard"
              rel="noreferrer"
              className="btn-ghost px-5 py-2.5"
            >
              GitHub <span aria-hidden="true">↗</span>
            </a>
          </div>
        </div>
      </section>
    </div>
  );
}
