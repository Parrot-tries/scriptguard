"""Unicode ranges and labels used by the deterministic Unicode engine."""

from __future__ import annotations

from typing import Final

ZWJ: Final = "\u200d"
ZWNJ: Final = "\u200c"
ZERO_WIDTH_SPACE: Final = "\u200b"
BOM: Final = "\ufeff"
SOFT_HYPHEN: Final = "\u00ad"
REPLACEMENT_CHAR: Final = "\ufffd"

COMMON_SCRIPTS: Final[tuple[str, ...]] = (
    "Devanagari",
    "Latin",
    "Arabic",
    "Cyrillic",
    "Greek",
    "Hebrew",
    "Bengali",
    "Gurmukhi",
    "Gujarati",
    "Oriya",
    "Tamil",
    "Telugu",
    "Kannada",
    "Malayalam",
    "Sinhala",
    "Thai",
    "Lao",
    "Tibetan",
    "Myanmar",
    "Georgian",
    "Armenian",
    "Hangul",
    "Hiragana",
    "Katakana",
    "Han",
    "Ethiopic",
    "Khmer",
    "Mongolian",
)

NAME_PREFIX_SCRIPTS: Final[dict[str, str]] = {
    "CJK": "Han",
    "IDEOGRAPHIC": "Han",
    "KANGXI": "Han",
    "HIRAGANA": "Hiragana",
    "KATAKANA": "Katakana",
    "HANGUL": "Hangul",
    "DEVANAGARI": "Devanagari",
}

BIDI_CONTROLS: Final[dict[str, str]] = {
    "\u200e": "LEFT-TO-RIGHT MARK",
    "\u200f": "RIGHT-TO-LEFT MARK",
    "\u061c": "ARABIC LETTER MARK",
    "\u202a": "LEFT-TO-RIGHT EMBEDDING",
    "\u202b": "RIGHT-TO-LEFT EMBEDDING",
    "\u202c": "POP DIRECTIONAL FORMATTING",
    "\u202d": "LEFT-TO-RIGHT OVERRIDE",
    "\u202e": "RIGHT-TO-LEFT OVERRIDE",
    "\u2066": "LEFT-TO-RIGHT ISOLATE",
    "\u2067": "RIGHT-TO-LEFT ISOLATE",
    "\u2068": "FIRST STRONG ISOLATE",
    "\u2069": "POP DIRECTIONAL ISOLATE",
}

# Unicode "Devanagari" block plus Devanagari Extended and Vedic Extensions.
DEVANAGARI_BLOCKS: Final[tuple[tuple[int, int], ...]] = (
    (0x0900, 0x097F),
    (0xA8E0, 0xA8FF),
    (0x1CD0, 0x1CFF),
)


def is_devanagari_codepoint(cp: int) -> bool:
    return any(lo <= cp <= hi for lo, hi in DEVANAGARI_BLOCKS)


def is_consonant(cp: int) -> bool:
    return (0x0915 <= cp <= 0x0939) or (0x0958 <= cp <= 0x095F) or (0x0978 <= cp <= 0x097F)


def is_independent_vowel(cp: int) -> bool:
    return (0x0904 <= cp <= 0x0914) or (0x0960 <= cp <= 0x0961)


def is_dependent_vowel_sign(cp: int) -> bool:
    return (
        cp in (0x093A, 0x093B)
        or (0x093E <= cp <= 0x094C)
        or (0x094E <= cp <= 0x094F)
        or (0x0955 <= cp <= 0x0957)
        or (0x0962 <= cp <= 0x0963)
    )


def is_virama(cp: int) -> bool:
    return cp == 0x094D


def is_nukta(cp: int) -> bool:
    return cp == 0x093C


def is_devanagari_digit(cp: int) -> bool:
    return 0x0966 <= cp <= 0x096F


def is_vedic_mark(cp: int) -> bool:
    return 0x1CD0 <= cp <= 0x1CFF


def is_format_char(ch: str) -> bool:
    return ch in (ZWJ, ZWNJ) or ch in BIDI_CONTROLS or ch in (BOM, ZERO_WIDTH_SPACE, SOFT_HYPHEN)


VISIBLE_CONTROL_NAMES: Final[dict[str, str]] = {
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
}


def display_safe_char(ch: str) -> str:
    """Render controls visibly so an evidence table never hides them."""
    if ch in VISIBLE_CONTROL_NAMES:
        return VISIBLE_CONTROL_NAMES[ch]
    cp = ord(ch)
    if ch.isspace() or (0x00 <= cp <= 0x1F) or (0x7F <= cp <= 0x9F) or ch in BIDI_CONTROLS or ch in (ZWJ, ZWNJ, ZERO_WIDTH_SPACE, BOM, SOFT_HYPHEN):
        return f"<U+{cp:04X}>"
    if cp > 0xFFFF:
        return f"<U+{cp:05X}>"
    return ch


def display_safe(text: str) -> str:
    return "".join(display_safe_char(ch) for ch in text)


def context_around(text: str, index: int, radius: int = 12) -> str:
    lo = max(0, index - radius)
    hi = min(len(text), index + radius + 1)
    prefix = "…" if lo > 0 else ""
    suffix = "…" if hi < len(text) else ""
    return prefix + display_safe(text[lo:hi]) + suffix
