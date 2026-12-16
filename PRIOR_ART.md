# SCRIPTGUARD Prior Art

Research was performed against public standards, open-source libraries, and commercial document-QA products. This document records overlap honestly and does not claim that SCRIPTGUARD is globally unique or patentable.

## Standards

### Unicode Standard Annex #15 — Normalization Forms

- Source: <https://unicode.org/reports/tr15/>
- Capability: defines NFC/NFD/NFKC/NFKD and canonical/compatibility equivalence.
- Overlap: SCRIPTGUARD reports normalization form, change counts, and normalization-only diffs.
- Difference: the standard defines normalization; SCRIPTGUARD applies it as one evidence layer inside a document export audit.

### Unicode Standard Annex #29 — Text Segmentation

- Source: <https://unicode.org/reports/tr29/>
- Capability: grapheme cluster boundaries.
- Overlap: grapheme-level diffing and cluster shaping.
- Difference: SCRIPTGUARD uses segmentation to compare source and PDF text and to shape clusters, not to implement a general text editor.

### Unicode Standard Annex #9 — Bidirectional Algorithm

- Source: <https://unicode.org/reports/tr9/>
- Capability: bidi control semantics.
- Overlap: SCRIPTGUARD counts bidi controls and invisible format characters as integrity signals.
- Difference: it does not reimplement bidi layout; it flags controls that commonly leak through conversions.

### Unicode Technical Standard #39 — Security Mechanisms (confusables)

- Source: <https://unicode.org/reports/tr39/>
- Capability: confusable/skeleton detection and mixed-script security guidance.
- Overlap: mixed-script and invisible-character reporting.
- Difference: SCRIPTGUARD reports script distribution and suspicious codepoints but does not perform identity-confusable skeleton matching.

### ISO 32000 / PDF specification

- Source: <https://pdfa.org/resource/iso-32000-pdf/>
- Capability: PDF object model, fonts, text operators, page geometry.
- Overlap: structure, font, and text-layer inspection.
- Difference: SCRIPTGUARD inspects a PDF against a supplied source; it is not a full PDF/A validator.

### PDF/A and veraPDF

- Source: <https://verapdf.org/>
- Capability: open-source PDF/A validation against ISO 19005 profiles.
- Overlap: embedded fonts, font programs, text presence.
- Difference: veraPDF validates conformance to archival profiles. SCRIPTGUARD compares the exported artifact to the authored source and reports shaping/rendering evidence; it does not claim PDF/A conformance.

## Open-source libraries

### HarfBuzz

- Source: <https://harfbuzz.github.io/>
- Capability: OpenType shaping across scripts.
- Overlap: SCRIPTGUARD uses HarfBuzz (via uharfbuzz) to shape grapheme clusters and detect missing glyphs.
- Difference: SCRIPTGUARD is not a shaper; it packages shape results into an audit report.

### PyMuPDF / MuPDF

- Source: <https://pymupdf.readthedocs.io/>
- Capability: PDF parsing, text extraction, page rendering.
- Overlap: text-layer extraction, font listing, rasterization.
- Difference: SCRIPTGUARD adds source comparison, shaping analysis, coverage semantics, persistence, and a review UI.

### fontTools

- Source: <https://fonttools.readthedocs.io/>
- Capability: OpenType/TrueType parsing, cmap inspection, subsetting.
- Overlap: embedded font program parsing and cmap coverage.
- Difference: SCRIPTGUARD correlates used codepoints, pages, missing glyphs, and source text.

### python-docx and BeautifulSoup

- Sources: <https://python-docx.readthedocs.io/>, <https://www.crummy.com/software/BeautifulSoup/>
- Capability: DOCX paragraph/table extraction and HTML text parsing.
- Overlap: source text ingestion.
- Difference: SCRIPTGUARD treats these as extractors and compares their output to the PDF.

### Pillow

- Source: <https://pillow.readthedocs.io/>
- Capability: image decoding and pixel operations.
- Overlap: reference-image validation and changed-pixel comparison.
- Difference: SCRIPTGUARD bounds the comparison to the first page and records a thresholded artifact.

## Commercial / end-user tools

### Adobe Acrobat Preflight and callas pdfToolbox

- Sources: <https://helpx.adobe.com/acrobat/using/preflight-pdfs.html>, <https://www.callassoftware.com/en/products/pdf-toolbox>
- Capability: print-production preflight, font embedding checks, PDF standards profiles, fixups.
- Overlap: embedded fonts, text presence, page geometry.
- Difference: these are profile-driven production tools. SCRIPTGUARD's distinguishing mechanism is an explicit source-versus-exported-text codepoint/grapheme diff combined with Devanagari shaping evidence in one local, scriptable report. SCRIPTGUARD does not implement fixups or print-color preflight.

### veraPDF (again, as a product workflow)

- Overlap: archival conformance.
- Difference: SCRIPTGUARD targets publishing QA for multilingual text fidelity, not archival validation.

### Enfocus PitStop

- Source: <https://www.enfocus.com/en/pitstop>
- Capability: PDF preflight and correction in production workflows.
- Overlap: font/text inspection.
- Difference: commercial desktop/server workflow; SCRIPTGUARD is inspect-only, local-first, and source-aware.

## Adjacent research topics

- Text extraction fidelity from PDF: reading order, glyph-to-Unicode mapping, ToUnicode cmap failures.
- Unicode normalization attacks and invisible-character smuggling.
- Complex-script shaping and font fallback: Devanagari conjuncts, matra reordering, ZWJ/ZWNJ.
- Document provenance and visual regression for publishing.
- Reproducible document QA: deterministic reports versus model-scored quality.

## Differentiation

The combination implemented here is:

1. explicit authored-source versus exported-PDF text comparison at codepoint and grapheme level;
2. Devanagari shaping evidence from real fonts;
3. embedded font/cmap coverage tied to the codepoints actually used;
4. bounded page rendering and optional reference-image diff;
5. one deterministic report schema with first-class `NOT_TESTED` coverage.

No single tool reviewed above combines all five in a local, open report. That is a product-positioning statement, not a patent claim.

## Unverified claims and open questions

- No formal usability study has compared SCRIPTGUARD's findings with professional preflight workflows.
- No claim is made about coverage of every PDF producer, font format, or OpenType feature.
- Reading-order differences are reported as text diffs, not classified as layout errors.
- Devanagari is the only complex script with dedicated fixtures in 0.1.0.
- Commercial tool capabilities were taken from public documentation; no reverse engineering or copying was performed.
- Patent databases were not exhaustively searched. Treat this as engineering prior-art research, not legal advice.
