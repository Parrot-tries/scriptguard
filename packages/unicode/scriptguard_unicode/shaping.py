"""HarfBuzz cluster shaping diagnostics using uharfbuzz + fontTools."""

from __future__ import annotations

import io
import unicodedata
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

import regex
import uharfbuzz as hb
from fontTools.ttLib import TTFont

from scriptguard_core.models import FontReport, ShapedCluster, ShapingReport

from .analysis import script_of_char
from .constants import (
    ZWJ,
    ZWNJ,
    display_safe,
    is_devanagari_codepoint,
)

MAX_UNIQUE_CLUSTERS_FOR_REPORT = 80
MAX_MISSING_EXAMPLES = 40
WHITESPACE_CATEGORIES = ("Z", "C")


@dataclass
class _FontHandle:
    label: str
    path: Path
    report: FontReport
    hb_font: Any
    cmap: set[int]


def _font_basic_report(label: str, path: Path, data: bytes) -> tuple[FontReport, set[int]]:
    digest = sha256(data).hexdigest()
    report = FontReport(source=path.name, role="text-shaping-font", parses=False, sha256=digest)
    try:
        tt = TTFont(io.BytesIO(data), fontNumber=0, lazy=True)
        try:
            names = tt["name"]
            report.family = names.getDebugName(16) or names.getDebugName(1)
            report.subfamily = names.getDebugName(17) or names.getDebugName(2)
            report.full_name = names.getDebugName(4)
            report.postscript_name = names.getDebugName(6)
            report.version = names.getDebugName(5)
        except Exception:
            pass
        report.tables = sorted(tt.keys())
        report.glyph_count = int(tt["maxp"].numGlyphs) if "maxp" in tt else None
        report.units_per_em = int(tt["head"].unitsPerEm) if "head" in tt else None
        report.is_variable = "fvar" in tt
        cmap_set: set[int] = set()
        try:
            cmap = tt.getBestCmap() or {}
            cmap_set = {int(cp) for cp in cmap.keys()}
            report.unicode_cmap_count = len(cmap_set)
        except Exception:
            pass
        report.parses = True
        tt.close()
        return report, cmap_set
    except Exception as exc:  # malformed font should not crash the pipeline
        report.error = f"Font could not be parsed: {type(exc).__name__}"
        return report, set()


def _build_font_handle(label: str, path: Path) -> _FontHandle | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    report, cmap = _font_basic_report(label, path, data)
    if not report.parses:
        return None
    try:
        blob = hb.Blob(data)
        face = hb.Face(blob)
        font = hb.Font(face)
    except Exception:
        return None
    return _FontHandle(label=label, path=path, report=report, hb_font=font, cmap=cmap)


def _shape_one(handle: _FontHandle, cluster: str) -> tuple[list[int], list[str], int]:
    buf = hb.Buffer()
    buf.add_str(cluster)
    buf.guess_segment_properties()
    hb.shape(handle.hb_font, buf)
    glyphs: list[int] = []
    glyph_names: list[str] = []
    missing = 0
    for info in buf.glyph_infos:
        gid = int(info.codepoint)
        glyphs.append(gid)
        if gid == 0:
            missing += 1
        try:
            glyph_names.append(str(handle.hb_font.glyph_to_string(gid)))
        except Exception:
            glyph_names.append(str(gid))
    return glyphs, glyph_names, missing


def _cluster_script(cluster: str) -> str:
    for ch in cluster:
        if unicodedata.category(ch).startswith(("L", "M")):
            return script_of_char(ch)
    return "Common"


def _all_ignorable(cluster: str) -> bool:
    for ch in cluster:
        cp = ord(ch)
        cat = unicodedata.category(ch)
        if cat.startswith("Z") or ch in ("\n", "\r", "\t"):
            continue
        if cp in (0x200C, 0x200D):
            continue
        if cat == "Cf":
            continue
        return False
    return True


def analyze_shaping(text: str, font_files: dict[str, Path] | None = None) -> ShapingReport:
    """Shape each non-whitespace grapheme cluster with the matching font.

    `cluster_count` counts every non-whitespace cluster occurrence that was
    shaped. `shaped_cluster_count` counts the distinct cluster forms that were
    shaped (and are eligible for the cluster table). Glyph and missing-glyph
    totals are occurrence-weighted.
    """
    handles: dict[str, _FontHandle] = {}
    for label, path in (font_files or {}).items():
        handle = _build_font_handle(label, Path(path))
        if handle is not None:
            handles[label] = handle

    report = ShapingReport()
    if not text:
        report.notes.append("Text is empty; there are no clusters to shape.")
        return report
    if not handles:
        report.notes.append("No readable shaping font was found. Set SCRIPTGUARD_FONT_DIR to a directory containing NotoSansDevanagari-Regular.ttf and NotoSans-Regular.ttf.")
        return report

    deva = handles.get("Devanagari")
    latin = handles.get("Latin")
    if latin is None:
        report.notes.append("Latin shaping font not found; non-Devanagari clusters fall back to the Devanagari font and may report missing glyphs.")
    if deva is None:
        report.notes.append("Devanagari shaping font not found; Devanagari clusters cannot be shaped with the intended font.")

    used_labels: set[str] = set()
    used_codepoints: dict[str, set[int]] = {}
    missing_codepoints: dict[str, set[int]] = {}
    # Shape cache is separate from the report table: totals stay exact even
    # when the displayed table is capped at MAX_UNIQUE_CLUSTERS_FOR_REPORT.
    shape_cache: dict[tuple[str, str], tuple[list[int], list[str], int]] = {}
    table_forms: dict[tuple[str, str], dict[str, Any]] = {}
    seen_forms: set[tuple[str, str]] = set()
    missing_examples: dict[tuple[str, str], ShapedCluster] = {}
    cluster_count = 0
    glyph_total = 0
    missing_total = 0

    for match in regex.finditer(r"\X", text):
        cluster = match.group(0)
        if not cluster or _all_ignorable(cluster):
            continue
        has_deva = any(is_devanagari_codepoint(ord(ch)) for ch in cluster)
        script = _cluster_script(cluster)
        if has_deva or script == "Devanagari":
            handle = deva or latin
        else:
            handle = latin or deva
        if handle is None:
            continue

        used_labels.add(handle.label)
        used_codepoints.setdefault(handle.label, set())
        missing_codepoints.setdefault(handle.label, set())
        for ch in cluster:
            cp = ord(ch)
            if ch in (ZWJ, ZWNJ) or ch.isspace():
                continue
            used_codepoints[handle.label].add(cp)
            if handle.cmap and cp not in handle.cmap:
                missing_codepoints[handle.label].add(cp)

        key = (handle.label, cluster)
        shaped = shape_cache.get(key)
        if shaped is None:
            shaped = _shape_one(handle, cluster)
            if len(shape_cache) < 4096:
                shape_cache[key] = shaped
        glyphs, glyph_names, missing = shaped

        if key not in seen_forms:
            seen_forms.add(key)
            if len(table_forms) < MAX_UNIQUE_CLUSTERS_FOR_REPORT:
                table_forms[key] = {
                    "glyphs": glyphs,
                    "glyph_names": glyph_names,
                    "missing": missing,
                    "occurrences": 0,
                    "script": script,
                }
        if key in table_forms:
            table_forms[key]["occurrences"] += 1

        cluster_count += 1
        glyph_total += len(glyphs)
        missing_total += missing
        if missing > 0 and key not in missing_examples and len(missing_examples) < MAX_MISSING_EXAMPLES:
            missing_examples[key] = ShapedCluster(
                text=display_safe(cluster),
                font=handle.label,
                codepoints=[f"U+{ord(ch):04X}" for ch in cluster],
                script=script,
                glyph_count=len(glyphs),
                glyphs=glyphs[:64],
                glyph_names=glyph_names[:64],
                missing_glyphs=missing,
                occurrences=1,
            )

    fonts_used: dict[str, FontReport] = {}
    for label in sorted(used_labels):
        handle = handles[label]
        rep = handle.report.model_copy(deep=True)
        rep.used_codepoints = len(used_codepoints.get(label, set()))
        missing_cps = sorted(missing_codepoints.get(label, set()))
        rep.used_missing_codepoints = [f"U+{cp:04X}" for cp in missing_cps[:48]]
        fonts_used[label] = rep

    example_models: list[ShapedCluster] = []
    for (label, cluster), info in table_forms.items():
        example_models.append(
            ShapedCluster(
                text=display_safe(cluster),
                font=label,
                codepoints=[f"U+{ord(ch):04X}" for ch in cluster],
                script=str(info["script"]),
                glyph_count=len(info["glyphs"]),
                glyphs=list(info["glyphs"])[:64],
                glyph_names=list(info["glyph_names"])[:64],
                missing_glyphs=int(info["missing"]),
                occurrences=int(info["occurrences"]),
            )
        )

    report.cluster_count = cluster_count
    report.shaped_cluster_count = len(seen_forms)
    report.glyph_count = glyph_total
    report.missing_glyph_count = missing_total
    report.missing_clusters = list(missing_examples.values())
    report.clusters = example_models
    report.clusters_truncated = len(seen_forms) > MAX_UNIQUE_CLUSTERS_FOR_REPORT
    report.fonts_used = fonts_used
    report.notes.append("Each non-whitespace grapheme cluster was shaped independently with HarfBuzz. Cluster-isolated shaping is a diagnostic; it is not a full paragraph layout engine.")
    if latin is None or deva is None:
        report.notes.append("Only fonts available in the configured font directory were used. Other scripts are not supported by the default bundled fonts.")
    if report.clusters_truncated:
        report.notes.append("The displayed cluster table is capped; totals cover all shaped cluster occurrences.")
    return report
