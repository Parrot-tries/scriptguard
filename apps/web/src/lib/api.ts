export type CheckStatus = "PASS" | "FAIL" | "WARNING" | "NOT_TESTED";
export type Severity = "FAIL" | "WARNING" | "INFO";
export type AnalysisState = "queued" | "running" | "completed" | "failed" | "cancelled";

export interface Settings {
  max_upload_mb: number;
  render_dpi: number;
  timeout_seconds: number;
  max_preview_pages: number;
  reference_diff_threshold: number;
}

export const DEFAULT_SETTINGS: Settings = {
  max_upload_mb: 20,
  render_dpi: 96,
  timeout_seconds: 120,
  max_preview_pages: 10,
  reference_diff_threshold: 0.02,
};

export interface InputInfo {
  role: string;
  filename: string;
  format: string;
  size_bytes: number;
  sha256: string;
}

export interface PreviewPage {
  page?: number;
  filename: string;
  url: string;
  width?: number;
  height?: number;
}

export interface AnalysisLinks {
  self: string;
  pages: string;
  report_json: string;
  report_html: string;
  report_summary: string;
}

export interface AnalysisSummary {
  id: string;
  status: AnalysisState;
  stage: string;
  progress: number;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  primary: InputInfo;
  summary: {
    status: CheckStatus | null;
    complete: boolean | null;
    findings_count: number | null;
    needs_ocr: boolean | null;
  };
  links: AnalysisLinks;
}

export interface AnalysisError {
  code: string;
  message: string;
  details: Record<string, unknown>;
}

export interface ExtractedTexts {
  primary: string | null;
  source: string | null;
  pdf: string | null;
}

export interface AnalysisDetail extends AnalysisSummary {
  cancel_requested: boolean;
  inputs: InputInfo[];
  settings: Settings;
  error: AnalysisError | null;
  report: Report | null;
  texts: ExtractedTexts | null;
  assets: {
    pages: PreviewPage[];
    reference_diff: PreviewPage | null;
  };
}

export interface Evidence {
  label: string;
  value: string;
}

export interface CheckResult {
  id: string;
  title: string;
  required: boolean;
  status: CheckStatus;
  summary: string;
  evidence: Evidence[];
  metrics: Record<string, unknown>;
  recommendation: string | null;
}

export interface Finding {
  id: string;
  check_id: string;
  code: string;
  title: string;
  severity: Severity;
  message: string;
  evidence: Evidence[];
  recommendation: string | null;
}

export interface ScriptSummary {
  script: string;
  codepoints: number;
  graphemes: number;
  percentage: number;
}

export interface LanguageSummary {
  primary_script: string;
  scripts: ScriptSummary[];
  devanagari_present: boolean;
  total_letters_marks: number;
  non_ascii_codepoints: number;
  mixed_script: boolean;
}

export interface Occurrence {
  index: number;
  codepoint: string;
  character: string;
  name: string;
  line: number;
  column: number;
  grapheme_index: number;
  context: string;
}

export interface IssueGroup {
  code: string;
  title: string;
  severity: Severity;
  message: string;
  count: number;
  codepoints: string[];
  occurrences: Occurrence[];
  truncated: boolean;
  recommendation: string | null;
}

export interface DevanagariSummary {
  present: boolean;
  consonants: number;
  independent_vowels: number;
  dependent_vowel_signs: number;
  virama: number;
  nukta: number;
  anusvara: number;
  visarga: number;
  candrabindu: number;
  avagraha: number;
  danda: number;
  double_danda: number;
  digits: number;
  vedic_marks: number;
  zwj: number;
  zwnj: number;
  conjunct_clusters: number;
  reordered_clusters: number;
  orphan_dependent_signs: number;
  standalone_viramas: number;
  cluster_examples: string[];
}

export interface UnicodeReport {
  codepoint_count: number;
  grapheme_count: number;
  line_count: number;
  non_ascii_codepoints: number;
  combining_mark_count: number;
  replacement_count: number;
  bidi_control_count: number;
  invisible_format_count: number;
  normalized_nfc: boolean;
  normalized_nfd: boolean;
  normalized_nfkc: boolean;
  nfc_change_count: number;
  nfd_change_count: number;
  normalization_form: string;
  language: LanguageSummary;
  devanagari: DevanagariSummary;
  issues: IssueGroup[];
  notes: string[];
}

export interface ShapedCluster {
  text: string;
  font: string | null;
  codepoints: string[];
  script: string;
  glyph_count: number;
  glyphs: number[];
  glyph_names: string[];
  missing_glyphs: number;
  occurrences: number;
}

export interface FontReport {
  source: string;
  role: string;
  embedded: boolean | null;
  parses: boolean;
  error: string | null;
  family: string | null;
  subfamily: string | null;
  full_name: string | null;
  postscript_name: string | null;
  version: string | null;
  sfnt_version: string | null;
  units_per_em: number | null;
  glyph_count: number | null;
  unicode_cmap_count: number;
  cmap_tables: string[];
  tables: string[];
  fs_type: number | null;
  fs_type_flags: string[];
  is_variable: boolean;
  sha256: string | null;
  used_codepoints: number;
  used_missing_codepoints: string[];
  pdf_subtype: string | null;
  pdf_extension: string | null;
  pdf_encoding: string | null;
  pages_used_on: number[];
}

export interface ShapingReport {
  cluster_count: number;
  shaped_cluster_count: number;
  glyph_count: number;
  missing_glyph_count: number;
  missing_clusters: ShapedCluster[];
  clusters: ShapedCluster[];
  clusters_truncated: boolean;
  fonts_used: Record<string, FontReport>;
  notes: string[];
}

export interface TextDiff {
  kind: "insert" | "delete" | "substitute" | "normalization_only" | "line_ending_only" | "reflow_only";
  unit: "codepoint" | "grapheme";
  original: string;
  extracted: string;
  original_codepoints: string[];
  extracted_codepoints: string[];
  original_start: number;
  extracted_start: number;
  line_original: number | null;
  line_extracted: number | null;
}

export interface ComparisonStats {
  original_codepoints: number;
  extracted_codepoints: number;
  original_graphemes: number;
  extracted_graphemes: number;
  inserted: number;
  deleted: number;
  substituted: number;
  normalization_only: number;
  line_ending_only: number;
  reflow_only: number;
  unchanged: number;
}

export interface ComparisonReport {
  mode: "exact";
  exact_equal: boolean;
  nfc_equal: boolean;
  integrity_equal: boolean;
  stats: ComparisonStats;
  diffs: TextDiff[];
  grapheme_diffs: TextDiff[];
  diffs_truncated: boolean;
  grapheme_diffs_truncated: boolean;
  notes: string[];
}

export interface PdfPageInfo {
  page: number;
  char_count: number;
  image_count: number;
  width: number;
  height: number;
  needs_ocr: boolean;
}

export interface PdfInspection {
  parsed: boolean;
  page_count: number;
  encrypted: boolean;
  metadata: Record<string, string>;
  needs_ocr: boolean;
  pages: PdfPageInfo[];
  fonts: FontReport[];
  text_char_count: number;
  text_extracted: boolean;
  producer: string | null;
  creator: string | null;
  notes: string[];
}

export interface LayoutIssue {
  page: number;
  kind: string;
  detail: string;
  text: string;
  bbox: number[];
  related_bbox: number[] | null;
}

export interface VisualComparison {
  executed: boolean;
  status: CheckStatus;
  summary: string;
  changed_ratio: number | null;
  threshold: number;
  width?: number;
  height?: number;
  reference_width?: number;
  reference_height?: number;
  size_mismatch?: boolean;
  changed_bbox?: number[] | null;
  diff_image?: string | null;
}

export interface RenderingReport {
  pages: { page: number; filename: string; width: number; height: number }[];
  pages_available: number;
  rendered_pages: number;
  dpi: number;
  layout_issues: LayoutIssue[];
  visual_comparison: VisualComparison | null;
  notes: string[];
}

export interface Report {
  schema_version: string;
  engine: Record<string, string>;
  analysis_id: string | null;
  generated_at: string;
  primary: InputInfo;
  inputs: InputInfo[];
  labels: Record<string, string>;
  status: CheckStatus;
  complete: boolean;
  verification_scope: string;
  language: LanguageSummary;
  extraction: {
    format: string;
    method: string;
    encoding: string | null;
    text_char_count: number;
    needs_ocr: boolean;
    warnings: string[];
  };
  checks: CheckResult[];
  findings: Finding[];
  unsupported_checks: { id: string; title: string; reason: string }[];
  recommended_actions: string[];
  comparison: ComparisonReport | null;
  unicode: UnicodeReport | null;
  shaping: ShapingReport | null;
  pdf: PdfInspection | null;
  rendering: RenderingReport | null;
  assets: {
    render_pages: { page: number; filename: string; width: number; height: number }[];
    reference_diff: string | null;
  };
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export async function parseApiError(response: Response): Promise<ApiError> {
  let code = "request_failed";
  let message = `Request failed with status ${response.status}.`;
  let details: Record<string, unknown> = {};
  try {
    const body = (await response.json()) as { error?: { code?: string; message?: string; details?: Record<string, unknown> } };
    if (body?.error) {
      code = body.error.code ?? code;
      message = body.error.message ?? message;
      details = body.error.details ?? {};
    }
  } catch {
    // Non-JSON error body; keep the status-based fallback.
  }
  return new ApiError(response.status, code, message, details);
}

export async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { cache: "no-store", ...init });
  if (!response.ok) {
    throw await parseApiError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export async function getAnalysis(id: string): Promise<AnalysisDetail> {
  return fetchJson<AnalysisDetail>(`/api/analyses/${encodeURIComponent(id)}`);
}

export async function listAnalyses(params: {
  limit?: number;
  offset?: number;
  status?: string;
}): Promise<{ items: AnalysisSummary[]; total: number; limit: number; offset: number }> {
  const query = new URLSearchParams();
  if (params.limit !== undefined) query.set("limit", String(params.limit));
  if (params.offset !== undefined) query.set("offset", String(params.offset));
  if (params.status) query.set("status", params.status);
  const suffix = query.toString() ? `?${query.toString()}` : "";
  return fetchJson(`/api/analyses${suffix}`);
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`;
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return (
    date.toLocaleString("en-GB", {
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      timeZone: "UTC",
    }) + " UTC"
  );
}

export function statusLabel(status: CheckStatus | AnalysisState | string): string {
  if (status === "NOT_TESTED") return "NOT TESTED";
  if (status === "queued") return "Queued";
  if (status === "running") return "Running";
  if (status === "completed") return "Completed";
  if (status === "failed") return "Failed";
  if (status === "cancelled") return "Cancelled";
  return status;
}
