"use client";

import { useState } from "react";
import type { ReactNode } from "react";
import type {
  AnalysisDetail,
  CheckResult,
  ComparisonReport,
  Finding,
  FontReport,
  PdfInspection,
  RenderingReport,
  Report,
  ShapingReport,
  UnicodeReport,
} from "@/lib/api";
import { formatBytes, formatDateTime, statusLabel } from "@/lib/api";
import { EmptyState, NoteList, SeverityPill, StatCard, StatusPill } from "@/components/ui";

function Panel({ title, note, children }: { title: string; note?: string; children: ReactNode }): ReactNode {
  return (
    <section className="panel p-5">
      <h3 className="font-display text-lg font-semibold text-ink-900">{title}</h3>
      {note ? <p className="mt-1 text-xs leading-5 text-ink-500">{note}</p> : null}
      <div className="mt-4">{children}</div>
    </section>
  );
}

function EvidenceList({ evidence }: { evidence: { label: string; value: string }[] }): ReactNode {
  if (!evidence.length) return null;
  return (
    <dl className="mt-3 grid gap-x-4 gap-y-1.5 sm:grid-cols-2">
      {evidence.map((item) => (
        <div key={`${item.label}-${item.value}`} className="text-xs">
          <dt className="font-mono text-[10px] uppercase tracking-wide text-ink-400">{item.label}</dt>
          <dd className="break-words text-ink-700">{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}

function CheckTable({ checks }: { checks: CheckResult[] }): ReactNode {
  return (
    <div className="overflow-x-auto">
      <table className="table-base">
        <thead>
          <tr>
            <th>Status</th>
            <th>Check</th>
            <th>Evidence summary</th>
            <th>Required</th>
          </tr>
        </thead>
        <tbody>
          {checks.map((check) => (
            <tr key={check.id}>
              <td>
                <StatusPill status={check.status} />
              </td>
              <td>
                <p className="font-semibold text-ink-800">{check.title}</p>
                <p className="font-mono text-[11px] text-ink-400">{check.id}</p>
              </td>
              <td>
                <p className="leading-6 text-ink-600">{check.summary}</p>
                {check.recommendation ? <p className="mt-1 text-xs leading-5 text-ember-700">{check.recommendation}</p> : null}
                <EvidenceList evidence={check.evidence} />
              </td>
              <td className="text-xs text-ink-500">{check.required ? "Yes" : "Optional"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function FindingCard({ finding }: { finding: Finding }): ReactNode {
  return (
    <article className="rounded-lg border border-paper-300 bg-paper-50 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <SeverityPill severity={finding.severity} />
        <span className="font-mono text-[11px] text-ink-400">{finding.check_id}</span>
        <span className="chip">{finding.code}</span>
      </div>
      <h4 className="mt-2 font-semibold text-ink-900">{finding.title}</h4>
      <p className="mt-1 text-sm leading-6 text-ink-600">{finding.message}</p>
      <EvidenceList evidence={finding.evidence} />
      {finding.recommendation ? (
        <p className="mt-2 rounded border border-ember-500/30 bg-ember-50 px-3 py-2 text-xs leading-5 text-ember-700">
          {finding.recommendation}
        </p>
      ) : null}
    </article>
  );
}

export function OverviewPanel({ report }: { report: Report }): ReactNode {
  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Verdict" value={<StatusPill status={report.status} />} hint={report.complete ? "All required checks ran" : "At least one required check did not run"} />
        <StatCard label="Findings" value={report.findings.length} hint="FAIL, WARNING, and INFO records" />
        <StatCard label="Checks" value={`${report.checks.filter((c) => c.status === "PASS").length}/${report.checks.length}`} hint="Passing checks" />
        <StatCard label="OCR needed" value={report.extraction.needs_ocr ? "Yes" : "No"} hint={report.extraction.needs_ocr ? "The text layer is absent; OCR was not performed" : "Text layer available"} />
      </div>

      <Panel title="Extraction" note={report.extraction.method}>
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <dt className="text-[11px] uppercase tracking-wide text-ink-400">Format</dt>
            <dd className="mt-0.5 font-mono text-xs text-ink-700">{report.extraction.format}</dd>
          </div>
          <div>
            <dt className="text-[11px] uppercase tracking-wide text-ink-400">Encoding</dt>
            <dd className="mt-0.5 font-mono text-xs text-ink-700">{report.extraction.encoding ?? "—"}</dd>
          </div>
          <div>
            <dt className="text-[11px] uppercase tracking-wide text-ink-400">Text characters</dt>
            <dd className="mt-0.5 tabular-nums text-ink-700">{report.extraction.text_char_count.toLocaleString()}</dd>
          </div>
          <div>
            <dt className="text-[11px] uppercase tracking-wide text-ink-400">Verification scope</dt>
            <dd className="mt-0.5 text-xs leading-5 text-ink-600">{report.verification_scope}</dd>
          </div>
        </dl>
        {report.extraction.warnings.length ? (
          <div className="mt-4 rounded border border-ember-500/30 bg-ember-50 px-3 py-2">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-ember-700">Extraction warnings</p>
            <NoteList notes={report.extraction.warnings} />
          </div>
        ) : null}
      </Panel>

      <Panel title="Check results" note="FAIL outranks WARNING, which outranks a required NOT TESTED. Optional visual checks never make a report incomplete.">
        <CheckTable checks={report.checks} />
      </Panel>

      <Panel title={`Findings (${report.findings.length})`} note="Findings are deterministic observations with evidence; they are not model judgements.">
        {report.findings.length ? (
          <div className="space-y-3">
            {report.findings.map((finding) => (
              <FindingCard key={finding.id} finding={finding} />
            ))}
          </div>
        ) : (
          <p className="text-sm text-ink-500">No findings were raised for this document.</p>
        )}
      </Panel>

      {report.recommended_actions.length ? (
        <Panel title="Recommended actions">
          <ol className="space-y-2 text-sm leading-6 text-ink-700">
            {report.recommended_actions.map((action, index) => (
              <li key={action} className="flex gap-3">
                <span className="font-mono text-xs text-ember-700">{String(index + 1).padStart(2, "0")}</span>
                <span>{action}</span>
              </li>
            ))}
          </ol>
        </Panel>
      ) : null}

      <Panel title="Unsupported checks" note="These are deliberately outside the engine's scope. They are listed so the report cannot imply coverage it does not have.">
        <div className="grid gap-3 sm:grid-cols-2">
          {report.unsupported_checks.map((item) => (
            <div key={item.id} className="rounded border border-paper-300 bg-paper-100/60 p-3">
              <p className="font-mono text-[11px] text-ink-400">{item.id}</p>
              <p className="mt-0.5 text-sm font-semibold text-ink-800">{item.title}</p>
              <p className="mt-1 text-xs leading-5 text-ink-500">{item.reason}</p>
            </div>
          ))}
        </div>
      </Panel>
    </div>
  );
}

function TextBlock({ title, text, hint }: { title: string; text: string | null; hint?: string }): ReactNode {
  const [copied, setCopied] = useState(false);
  if (text === null) {
    return (
      <Panel title={title}>
        <p className="text-sm text-ink-500">Not supplied for this analysis.</p>
      </Panel>
    );
  }
  async function copy() {
    if (text === null) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }
  return (
    <Panel title={title} note={hint}>
      <div className="mb-2 flex items-center justify-between gap-2 text-xs text-ink-400">
        <span className="tabular-nums">
          {text.length.toLocaleString()} code units · {text.split(/\r\n|\r|\n/).length.toLocaleString()} lines
        </span>
        <button type="button" onClick={() => void copy()} className="btn-ghost px-2.5 py-1 text-xs">
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <pre className="max-h-[420px] overflow-auto rounded border border-paper-300 bg-paper-100/70 p-3 font-mono text-xs leading-6 text-ink-800">
        {text || "(empty text)"}
      </pre>
    </Panel>
  );
}

function DiffTable({ comparison }: { comparison: ComparisonReport }): ReactNode {
  if (!comparison.diffs.length) {
    return <p className="text-sm text-ink-500">No code-point differences were recorded.</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="table-base">
        <thead>
          <tr>
            <th>Kind</th>
            <th>Original</th>
            <th>Extracted</th>
            <th>Lines</th>
            <th>Code points</th>
          </tr>
        </thead>
        <tbody>
          {comparison.diffs.slice(0, 60).map((diff, index) => (
            <tr key={`${diff.kind}-${index}`}>
              <td>
                <span className="chip">{diff.kind}</span>
              </td>
              <td className="max-w-[18rem] break-words font-mono text-xs">{diff.original || "∅"}</td>
              <td className="max-w-[18rem] break-words font-mono text-xs">{diff.extracted || "∅"}</td>
              <td className="whitespace-nowrap text-xs text-ink-500">
                {diff.line_original ?? "?"} → {diff.line_extracted ?? "?"}
              </td>
              <td className="font-mono text-[11px] text-ink-500">
                {diff.original_codepoints.join(" ")} {diff.original_codepoints.length && diff.extracted_codepoints.length ? "→" : ""}{" "}
                {diff.extracted_codepoints.join(" ")}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {comparison.diffs.length > 60 ? (
        <p className="mt-2 text-xs text-ink-400">Showing 60 of {comparison.diffs.length} diffs. Full data is in the JSON report.</p>
      ) : null}
      {comparison.diffs_truncated ? (
        <p className="mt-2 text-xs text-ember-700">The engine capped the stored diff list; counts remain complete.</p>
      ) : null}
    </div>
  );
}

export function TextPanel({ detail, report }: { detail: AnalysisDetail; report: Report }): ReactNode {
  const texts = detail.texts;
  return (
    <div className="space-y-5">
      {report.comparison ? (
        <Panel title="Comparison" note="Exact code-point comparison. Normalization-only and whitespace-only differences are classified separately from integrity changes.">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard label="Inserted" value={report.comparison.stats.inserted} />
            <StatCard label="Deleted" value={report.comparison.stats.deleted} />
            <StatCard label="Substituted" value={report.comparison.stats.substituted} />
            <StatCard label="Normalization only" value={report.comparison.stats.normalization_only} />
          </div>
          <dl className="mt-4 grid gap-x-6 gap-y-2 text-xs text-ink-500 sm:grid-cols-3">
            <div>
              <dt className="uppercase tracking-wide">Raw equal</dt>
              <dd className="font-mono text-ink-700">{report.comparison.exact_equal ? "yes" : "no"}</dd>
            </div>
            <div>
              <dt className="uppercase tracking-wide">NFC equal</dt>
              <dd className="font-mono text-ink-700">{report.comparison.nfc_equal ? "yes" : "no"}</dd>
            </div>
            <div>
              <dt className="uppercase tracking-wide">Integrity equal</dt>
              <dd className="font-mono text-ink-700">{report.comparison.integrity_equal ? "yes" : "no"}</dd>
            </div>
          </dl>
          <div className="mt-4">
            <DiffTable comparison={report.comparison} />
          </div>
          <NoteList notes={report.comparison.notes} />
        </Panel>
      ) : (
        <Panel title="Comparison">
          <p className="text-sm text-ink-500">
            No source/PDF pair was available. Supply a rendered PDF for a TXT/DOCX/HTML primary, or a reference source for a PDF primary.
          </p>
        </Panel>
      )}

      <TextBlock title="Primary text" text={texts?.primary ?? null} hint={`Extracted from ${report.primary.filename} using ${report.extraction.method}.`} />
      <TextBlock title="Source text" text={texts?.source ?? null} hint="The authored TXT/DOCX/HTML side of the comparison." />
      <TextBlock title="PDF text layer" text={texts?.pdf ?? null} hint="The text layer as read by MuPDF. This is what downstream readers can copy or index." />
    </div>
  );
}

function ScriptTable({ unicode }: { unicode: UnicodeReport }): ReactNode {
  if (!unicode.language.scripts.length) {
    return <p className="text-sm text-ink-500">No letters or combining marks were found.</p>;
  }
  return (
    <table className="table-base">
      <thead>
        <tr>
          <th>Script</th>
          <th>Code points</th>
          <th>Graphemes</th>
          <th>Share</th>
        </tr>
      </thead>
      <tbody>
        {unicode.language.scripts.map((script) => (
          <tr key={script.script}>
            <td className="font-semibold">{script.script}</td>
            <td className="tabular-nums">{script.codepoints.toLocaleString()}</td>
            <td className="tabular-nums">{script.graphemes.toLocaleString()}</td>
            <td className="tabular-nums">{script.percentage.toFixed(2)}%</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function UnicodePanel({ unicode }: { unicode: UnicodeReport | null }): ReactNode {
  if (!unicode) return <EmptyState title="Unicode analysis not tested" description="No primary text was available, so Unicode checks could not run." />;
  const dev = unicode.devanagari;
  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Code points" value={unicode.codepoint_count.toLocaleString()} />
        <StatCard label="Graphemes" value={unicode.grapheme_count.toLocaleString()} />
        <StatCard label="Normalization" value={unicode.normalization_form} hint={unicode.normalized_nfc ? "Input is already NFC" : "NFC normalization would change the text"} />
        <StatCard label="Replacement chars" value={unicode.replacement_count} hint="U+FFFD usually means an earlier lossy conversion" />
      </div>

      <Panel title="Integrity signals">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {[
            ["Combining marks", unicode.combining_mark_count],
            ["Bidi controls", unicode.bidi_control_count],
            ["Invisible format", unicode.invisible_format_count],
            ["Non-ASCII", unicode.non_ascii_codepoints],
            ["NFC changes", unicode.nfc_change_count],
            ["NFD changes", unicode.nfd_change_count],
            ["Lines", unicode.line_count],
            ["NFKC stable", unicode.normalized_nfkc ? "yes" : "no"],
          ].map(([label, value]) => (
            <div key={String(label)} className="rounded border border-paper-300 bg-paper-100/60 px-3 py-2">
              <p className="text-[10px] font-semibold uppercase tracking-wide text-ink-400">{label}</p>
              <p className="mt-0.5 font-mono text-sm text-ink-800">{value}</p>
            </div>
          ))}
        </div>
      </Panel>

      <Panel title="Language and scripts">
        <p className="mb-3 text-sm text-ink-600">
          Primary script: <span className="font-semibold text-ink-900">{unicode.language.primary_script}</span>
          {" · "}
          {unicode.language.mixed_script ? "mixed-script document" : "single-script document"}
          {" · "}
          {unicode.language.devanagari_present ? "Devanagari present" : "no Devanagari"}
        </p>
        <ScriptTable unicode={unicode} />
      </Panel>

      <Panel title="Devanagari inventory" note="Shaping-adjacent counts are computed directly from code points; the shaping tab verifies glyph output separately.">
        <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-5">
          {Object.entries({
            Consonants: dev.consonants,
            "Independent vowels": dev.independent_vowels,
            "Vowel signs": dev.dependent_vowel_signs,
            Viramas: dev.virama,
            Nukta: dev.nukta,
            Anusvara: dev.anusvara,
            Visarga: dev.visarga,
            Candrabindu: dev.candrabindu,
            Danda: dev.danda,
            "Double danda": dev.double_danda,
            Digits: dev.digits,
            ZWJ: dev.zwj,
            ZWNJ: dev.zwnj,
            "Conjunct clusters": dev.conjunct_clusters,
            "Reordered clusters": dev.reordered_clusters,
            "Orphan signs": dev.orphan_dependent_signs,
            "Standalone viramas": dev.standalone_viramas,
          }).map(([label, value]) => (
            <div key={label} className="rounded border border-paper-300 bg-paper-50 px-3 py-2">
              <p className="text-[10px] uppercase tracking-wide text-ink-400">{label}</p>
              <p className="font-mono text-sm text-ink-800">{value}</p>
            </div>
          ))}
        </div>
        {dev.cluster_examples.length ? (
          <p className="mt-3 text-xs text-ink-500">
            Cluster examples:{" "}
            {dev.cluster_examples.slice(0, 16).map((example) => (
              <span key={example} className="chip mr-1 mt-1">
                {example}
              </span>
            ))}
          </p>
        ) : null}
      </Panel>

      <Panel title={`Unicode issues (${unicode.issues.length})`}>
        {unicode.issues.length ? (
          <div className="space-y-3">
            {unicode.issues.map((issue) => (
              <article key={issue.code} className="rounded-lg border border-paper-300 bg-paper-50 p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <SeverityPill severity={issue.severity} />
                  <span className="chip">{issue.code}</span>
                  <span className="text-xs text-ink-500">×{issue.count}</span>
                </div>
                <h4 className="mt-2 font-semibold text-ink-900">{issue.title}</h4>
                <p className="mt-1 text-sm leading-6 text-ink-600">{issue.message}</p>
                {issue.codepoints.length ? (
                  <p className="mt-2 font-mono text-[11px] text-ink-500">{issue.codepoints.join(" · ")}</p>
                ) : null}
                {issue.occurrences.length ? (
                  <div className="mt-3 overflow-x-auto">
                    <table className="table-base text-xs">
                      <thead>
                        <tr>
                          <th>Line</th>
                          <th>Column</th>
                          <th>Code point</th>
                          <th>Name</th>
                          <th>Context</th>
                        </tr>
                      </thead>
                      <tbody>
                        {issue.occurrences.slice(0, 10).map((occurrence, index) => (
                          <tr key={`${issue.code}-${index}`}>
                            <td className="tabular-nums">{occurrence.line}</td>
                            <td className="tabular-nums">{occurrence.column}</td>
                            <td className="font-mono">{occurrence.codepoint}</td>
                            <td>{occurrence.name}</td>
                            <td className="font-mono text-[11px]">{occurrence.context}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : null}
                {issue.recommendation ? <p className="mt-2 text-xs leading-5 text-ember-700">{issue.recommendation}</p> : null}
              </article>
            ))}
          </div>
        ) : (
          <p className="text-sm text-ink-500">No Unicode issues were detected.</p>
        )}
        <div className="mt-4">
          <NoteList notes={unicode.notes} />
        </div>
      </Panel>
    </div>
  );
}

export function ShapingPanel({ shaping }: { shaping: ShapingReport | null }): ReactNode {
  if (!shaping) return <EmptyState title="Shaping not tested" description="No text layer or shaping font was available." />;
  const fonts = Object.entries(shaping.fonts_used);
  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Grapheme clusters" value={shaping.cluster_count} />
        <StatCard label="Shaped clusters" value={shaping.shaped_cluster_count} />
        <StatCard label="Glyphs" value={shaping.glyph_count} />
        <StatCard label="Missing glyphs" value={shaping.missing_glyph_count} hint="Clusters containing .notdef output" />
      </div>

      <Panel title="Fonts used for shaping" note="HarfBuzz shapes each cluster independently. This is a diagnostic, not a full paragraph layout engine.">
        {fonts.length ? (
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Role</th>
                  <th>Family</th>
                  <th>Used code points</th>
                  <th>Missing glyphs</th>
                  <th>Tables</th>
                </tr>
              </thead>
              <tbody>
                {fonts.map(([label, font]) => (
                  <tr key={label}>
                    <td className="font-mono text-xs">{label}</td>
                    <td>
                      <p className="font-semibold">{font.family ?? "unknown"}</p>
                      <p className="text-[11px] text-ink-400">{font.source}</p>
                    </td>
                    <td className="tabular-nums">{font.used_codepoints}</td>
                    <td className="font-mono text-xs">{font.used_missing_codepoints.join(", ") || "none"}</td>
                    <td className="font-mono text-[11px] text-ink-500">{font.tables.join(" ") || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-sm text-ink-500">No shaping font was readable.</p>
        )}
      </Panel>

      <Panel title="Cluster table" note={shaping.clusters_truncated ? "The engine stores at most 80 unique clusters; totals remain complete." : "Unique clusters with occurrence counts."}>
        {shaping.clusters.length ? (
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead>
                <tr>
                  <th>Cluster</th>
                  <th>Script</th>
                  <th>Font</th>
                  <th>Code points</th>
                  <th>Glyphs</th>
                  <th>Missing</th>
                  <th>Uses</th>
                </tr>
              </thead>
              <tbody>
                {shaping.clusters.slice(0, 40).map((cluster, index) => (
                  <tr key={`${cluster.text}-${index}`}>
                    <td className="text-base">{cluster.text}</td>
                    <td className="text-xs">{cluster.script}</td>
                    <td className="font-mono text-[11px]">{cluster.font ?? "—"}</td>
                    <td className="font-mono text-[11px] text-ink-500">{cluster.codepoints.join(" ")}</td>
                    <td className="tabular-nums">{cluster.glyph_count}</td>
                    <td className="tabular-nums">{cluster.missing_glyphs}</td>
                    <td className="tabular-nums">{cluster.occurrences}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-sm text-ink-500">No clusters were available to shape.</p>
        )}
        {shaping.clusters.length > 40 ? (
          <p className="mt-2 text-xs text-ink-400">Showing 40 of {shaping.clusters.length} stored clusters.</p>
        ) : null}
        <div className="mt-3">
          <NoteList notes={shaping.notes} />
        </div>
      </Panel>
    </div>
  );
}

function FontTable({ fonts }: { fonts: FontReport[] }): ReactNode {
  if (!fonts.length) return <p className="text-sm text-ink-500">No fonts were found in the PDF.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="table-base">
        <thead>
          <tr>
            <th>Source</th>
            <th>Family</th>
            <th>Embedded</th>
            <th>Parsed</th>
            <th>Used</th>
            <th>Missing from cmap</th>
            <th>Pages</th>
          </tr>
        </thead>
        <tbody>
          {fonts.map((font, index) => (
            <tr key={`${font.source}-${index}`}>
              <td>
                <p className="font-mono text-xs">{font.source}</p>
                {font.error ? <p className="mt-0.5 text-[11px] text-ember-700">{font.error}</p> : null}
              </td>
              <td>
                <p className="font-semibold">{font.family ?? "unknown"}</p>
                <p className="text-[11px] text-ink-400">
                  {[font.subfamily, font.pdf_subtype, font.pdf_encoding].filter(Boolean).join(" · ") || "—"}
                </p>
              </td>
              <td className="text-xs">{font.embedded === null ? "—" : font.embedded ? "yes" : "no"}</td>
              <td className="text-xs">{font.parses ? "yes" : "no"}</td>
              <td className="tabular-nums">{font.used_codepoints}</td>
              <td className="font-mono text-[11px]">{font.used_missing_codepoints.join(", ") || "none"}</td>
              <td className="text-xs">{font.pages_used_on.join(", ") || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function PdfPanel({ pdf }: { pdf: PdfInspection | null }): ReactNode {
  if (!pdf) return <EmptyState title="No PDF inspected" description="Supply an exported PDF to inspect its structure, text layer, and embedded fonts." />;
  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Pages" value={pdf.page_count} />
        <StatCard label="Text characters" value={pdf.text_char_count.toLocaleString()} />
        <StatCard label="Fonts" value={pdf.fonts.length} />
        <StatCard label="Needs OCR" value={pdf.needs_ocr ? "Yes" : "No"} hint={pdf.needs_ocr ? "No usable text layer; OCR was not run" : "Text layer present"} />
      </div>

      <Panel title="Document" note={`Encrypted: ${pdf.encrypted ? "yes" : "no"} · Parsed: ${pdf.parsed ? "yes" : "no"}`}>
        <div className="overflow-x-auto">
          <table className="table-base">
            <thead>
              <tr>
                <th>Page</th>
                <th>Size (pt)</th>
                <th>Characters</th>
                <th>Images</th>
                <th>Needs OCR</th>
              </tr>
            </thead>
            <tbody>
              {pdf.pages.map((page) => (
                <tr key={page.page}>
                  <td className="tabular-nums">{page.page}</td>
                  <td className="tabular-nums">
                    {page.width.toFixed(1)} × {page.height.toFixed(1)}
                  </td>
                  <td className="tabular-nums">{page.char_count.toLocaleString()}</td>
                  <td className="tabular-nums">{page.image_count}</td>
                  <td className="text-xs">{page.needs_ocr ? "yes" : "no"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {pdf.notes.length ? (
          <div className="mt-3">
            <NoteList notes={pdf.notes} />
          </div>
        ) : null}
        {Object.keys(pdf.metadata).length ? (
          <dl className="mt-4 grid gap-x-6 gap-y-2 text-xs sm:grid-cols-2">
            {Object.entries(pdf.metadata).map(([key, value]) => (
              <div key={key}>
                <dt className="uppercase tracking-wide text-ink-400">{key}</dt>
                <dd className="break-words text-ink-700">{value}</dd>
              </div>
            ))}
          </dl>
        ) : null}
      </Panel>

      <Panel title="Embedded fonts" note="Font programs are parsed with fontTools. Used code points are the characters the PDF actually maps through each font.">
        <FontTable fonts={pdf.fonts} />
      </Panel>
    </div>
  );
}

export function RenderingPanel({ detail, rendering }: { detail: AnalysisDetail; rendering: RenderingReport | null }): ReactNode {
  if (!rendering) return <EmptyState title="Rendering not tested" description="No PDF was available to rasterize." />;
  const comparison = rendering.visual_comparison;
  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Pages available" value={rendering.pages_available} />
        <StatCard label="Pages rendered" value={rendering.rendered_pages} />
        <StatCard label="DPI" value={rendering.dpi} />
        <StatCard label="Layout issues" value={rendering.layout_issues.length} hint="Geometry observations, not visual proof" />
      </div>

      {comparison ? (
        <Panel title="Reference comparison" note={comparison.summary}>
          <div className="flex flex-wrap items-center gap-3">
            <StatusPill status={comparison.status} />
            <span className="text-xs text-ink-500">
              {comparison.executed ? `Changed ratio ${comparison.changed_ratio !== null ? (comparison.changed_ratio * 100).toFixed(2) : "—"}%` : "Not executed"}
              {" · "}Threshold {(comparison.threshold * 100).toFixed(2)}%
            </span>
            {comparison.size_mismatch ? (
              <span className="rounded border border-ember-500/40 bg-ember-50 px-2 py-0.5 text-xs text-ember-700">size mismatch</span>
            ) : null}
          </div>
          {comparison.width && comparison.height ? (
            <p className="mt-2 font-mono text-[11px] text-ink-500">
              page {comparison.width}×{comparison.height} · reference {comparison.reference_width}×{comparison.reference_height}
            </p>
          ) : null}
          {detail.assets.reference_diff ? (
            <div className="mt-4">
              <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-400">Difference overlay</p>
              <img
                src={detail.assets.reference_diff.url}
                alt="Difference overlay between the rendered page and the reference image"
                className="max-h-[520px] w-auto rounded border border-paper-300 bg-paper-50"
              />
            </div>
          ) : null}
          {comparison.changed_bbox ? (
            <p className="mt-2 font-mono text-[11px] text-ink-500">Changed bounding box: [{comparison.changed_bbox.join(", ")}]</p>
          ) : null}
        </Panel>
      ) : (
        <Panel title="Reference comparison">
          <p className="text-sm text-ink-500">No reference image was supplied; visual regression was not tested.</p>
        </Panel>
      )}

      <Panel title="Rendered page previews" note="PNG previews from MuPDF at the configured DPI. They show the exported artifact, not a re-creation.">
        {detail.assets.pages.length ? (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {detail.assets.pages.map((page) => (
              <figure key={page.filename} className="rounded border border-paper-300 bg-paper-100/60 p-2">
                <img
                  src={page.url}
                  alt={`Rendered preview of page ${page.page ?? ""}`}
                  className="h-auto w-full rounded border border-paper-200 bg-white"
                />
                <figcaption className="mt-2 flex items-center justify-between font-mono text-[11px] text-ink-500">
                  <span>{page.filename}</span>
                  <span>
                    {page.width}×{page.height}
                  </span>
                </figcaption>
              </figure>
            ))}
          </div>
        ) : (
          <p className="text-sm text-ink-500">No page previews are available.</p>
        )}
      </Panel>

      {rendering.layout_issues.length ? (
        <Panel title="Layout issues">
          <table className="table-base">
            <thead>
              <tr>
                <th>Page</th>
                <th>Kind</th>
                <th>Detail</th>
                <th>Bounding box</th>
              </tr>
            </thead>
            <tbody>
              {rendering.layout_issues.map((issue, index) => (
                <tr key={index}>
                  <td className="tabular-nums">{issue.page}</td>
                  <td className="font-mono text-xs">{issue.kind}</td>
                  <td className="text-sm">{issue.detail}</td>
                  <td className="font-mono text-[11px]">[{issue.bbox.join(", ")}]</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      ) : null}

      <Panel title="Rendering notes">
        <NoteList notes={rendering.notes} />
      </Panel>
    </div>
  );
}

export function InputSummary({ detail }: { detail: AnalysisDetail }): ReactNode {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title="Inputs">
        <table className="table-base">
          <thead>
            <tr>
              <th>Role</th>
              <th>File</th>
              <th>Size</th>
              <th>SHA-256</th>
            </tr>
          </thead>
          <tbody>
            {detail.inputs.map((input) => (
              <tr key={input.role}>
                <td className="font-mono text-xs">{input.role}</td>
                <td className="text-sm font-medium">{input.filename}</td>
                <td className="whitespace-nowrap text-xs">{formatBytes(input.size_bytes)}</td>
                <td className="max-w-[12rem] break-all font-mono text-[10px] text-ink-400">{input.sha256}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
      <Panel title="Settings used">
        <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
          {Object.entries(detail.settings).map(([key, value]) => (
            <div key={key}>
              <dt className="text-[11px] uppercase tracking-wide text-ink-400">{key.replaceAll("_", " ")}</dt>
              <dd className="font-mono text-xs text-ink-700">{String(value)}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-3 text-xs text-ink-400">
          Created {formatDateTime(detail.created_at)} · Started {formatDateTime(detail.started_at)} · Completed {formatDateTime(detail.completed_at)}
        </p>
      </Panel>
    </div>
  );
}

export function TabLabel({ status, children }: { status: string; children: ReactNode }): ReactNode {
  return (
    <span className="inline-flex items-center gap-1.5">
      {children}
      <span className="text-[10px] text-ink-400">{statusLabel(status)}</span>
    </span>
  );
}
