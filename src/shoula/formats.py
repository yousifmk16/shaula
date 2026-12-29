"""Universal script/text format parser, placeholder validator, and lossless reassembler.

Supports novels (default, 100% backward-compatible with Re:Zero), SRT/VTT/ASS subtitles,
visual novel / game dialogue scripts, screenplays, and Markdown articles/essays.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

ScriptFormat = Literal["novel", "srt", "vtt", "ass", "screenplay", "vn_script", "article"]

# Protected formatting / markup / control tokens that must never be corrupted or flagged as Latin leaks.
PROTECTED_TOKEN_RE = re.compile(
    r"(`[^`]+`"
    r"|https?://\S+"
    r"|\[[^\]]+\]\([^)]+\)"
    r"|\{\\[^}]+\}"
    r"|<\/?[A-Za-z][^>]*>"
    r"|\{[A-Za-z0-9_.-]+\}"
    r"|%\d*\$?[sdif]"
    r"|\[(?:wait|pause|br|shake|flash|sfx:[^\]]+|color[^\]]*|/color)\]"
    r"|\[[A-Z0-9_ -]{2,24}\]"
    r"|\\[Nn]"
    r"|\d{1,2}:\d{2}:\d{2}[,.]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[,.]\d{3}"
    r"|^(?:INT\.|EXT\.|INT\./EXT\.|I/E\.|FADE IN:|FADE OUT:|CUT TO:)[^\n]*$)",
    re.MULTILINE,
)

# Narrower subset used for exact 1:1 placeholder/tag parity checks between source unit and translation.
_PARITY_TOKEN_RE = re.compile(
    r"(\{\\[^}]+\}"
    r"|<\/?[A-Za-z][^>]*>"
    r"|\{[A-Za-z0-9_.-]+\}"
    r"|%\d*\$?[sdif]"
    r"|\[(?:wait|pause|br|shake|flash|sfx:[^\]]+|color[^\]]*|/color)\]"
    r"|\[[A-Z0-9_ -]{2,24}\]"
    r"|\\[Nn]"
    r"|`[^`]+`)"
)

_SRT_TS_RE = re.compile(r"^\d{1,2}:\d{2}:\d{2}[,.]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[,.]\d{3}")
_SLUGLINE_RE = re.compile(r"^(?:INT\.|EXT\.|INT\./EXT\.|I/E\.|FADE IN:|FADE OUT:|CUT TO:)", re.IGNORECASE)
_VN_TAG_RE = re.compile(r"^\[[A-Z0-9_ -]{2,24}\]\s*")
_PARAGRAPH_SPLIT_RE = re.compile(r"\n\s*\n+")


@dataclass
class ParsedScript:
    """Lossless parsed representation of any text/script format."""

    format: ScriptFormat
    units: list[str]
    skeleton: dict[str, Any] = field(default_factory=dict)


def detect_script_format(text: str, filename: str | None = None) -> ScriptFormat:
    """Auto-detect script format from filename extension or content heuristics."""
    if filename:
        ext = Path(filename).suffix.lower()
        if ext == ".srt":
            return "srt"
        if ext == ".vtt":
            return "vtt"
        if ext == ".ass":
            return "ass"

    stripped = text.lstrip("\ufeff \t\r\n")
    if stripped.startswith("WEBVTT"):
        return "vtt"
    if "[Events]" in text and "Dialogue:" in text:
        return "ass"

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if any(_SRT_TS_RE.match(ln) for ln in lines[:20]):
        return "srt"
    if any(_SLUGLINE_RE.match(ln) for ln in lines[:15]):
        return "screenplay"
    has_vn_tag = sum(1 for ln in lines[:25] if _VN_TAG_RE.match(ln)) >= 2
    has_vn_token = any(re.search(r"(\{[A-Za-z0-9_.-]+\}|\\[Nn]|%\d*\$?[sdif])", ln) for ln in lines[:25])
    if has_vn_tag or has_vn_token:
        return "vn_script"
    if any(ln.startswith(("# ", "## ", "```")) for ln in lines[:20]):
        return "article"
    return "novel"


def extract_protected_tokens(text: str) -> list[str]:
    """Return ordered list of formatting/placeholder tokens for strict 1:1 parity checking."""
    return _PARITY_TOKEN_RE.findall(text)


def check_placeholder_parity(source_unit: str, translated_unit: str) -> tuple[list[str], list[str]]:
    """Compare protected tokens in source vs translation; return `(missing, extra)`."""
    src_counts = Counter(extract_protected_tokens(source_unit))
    dst_counts = Counter(extract_protected_tokens(translated_unit))
    missing: list[str] = []
    extra: list[str] = []
    for tok, cnt in src_counts.items():
        diff = cnt - dst_counts.get(tok, 0)
        if diff > 0:
            missing.extend([tok] * diff)
    for tok, cnt in dst_counts.items():
        diff = cnt - src_counts.get(tok, 0)
        if diff > 0:
            extra.extend([tok] * diff)
    return missing, extra


def format_guidance_note(fmt: ScriptFormat) -> str:
    """Return a concise 1-line format rule for `context.md` (empty for standard novels)."""
    notes: dict[ScriptFormat, str] = {
        "novel": "",
        "srt": "SRT subtitle format: keep lines concise and readable, preserve inline tags (e.g., <i>, </i>) and leading dialogue dashes (-) verbatim.",
        "vtt": "WebVTT subtitle format: keep lines concise and readable, preserve inline tags (e.g., <i>, </i>) and leading dialogue dashes (-) verbatim.",
        "ass": "ASS/SSA subtitle format: keep lines concise and preserve all override blocks (e.g., {\\i1}, {\\i0}) and \\N line breaks verbatim.",
        "vn_script": "Visual novel / game dialogue script: preserve speaker tags (e.g., [ARIA]), placeholders ({player_name}, %d), override tags ({\\i1}), and \\N verbatim; keep lines natural and character-distinct.",
        "screenplay": "Screenplay format: keep dialogue crisp and speakable in natural Literary MSA, keep stage directions concise, and preserve any Markdown heading or inline code verbatim.",
        "article": "Markdown article/essay format: preserve Markdown structure, inline code (`...`), URLs, and technical identifiers verbatim.",
    }
    return notes.get(fmt, "")


def _split_novel_paragraphs(text: str) -> list[str]:
    return [p.strip() for p in _PARAGRAPH_SPLIT_RE.split(text.strip()) if p.strip()]


def parse_script(
    text: str,
    *,
    fmt: str = "auto",
    filename: str | None = None,
) -> ParsedScript:
    """Parse text/script into translatable single-line units plus a lossless skeleton."""
    norm = text.lstrip("\ufeff").replace("\r\n", "\n")
    detected: ScriptFormat = detect_script_format(norm, filename) if fmt == "auto" else fmt  # type: ignore[assignment]

    if detected == "novel":
        return ParsedScript(format="novel", units=_split_novel_paragraphs(norm), skeleton={})

    raw_lines = norm.split("\n")
    template: list[dict[str, Any]] = []
    units: list[str] = []

    if detected in ("srt", "vtt"):
        in_header = detected == "vtt"
        for line in raw_lines:
            s = line.strip()
            if in_header:
                template.append({"kind": "raw", "text": line})
                if not s:
                    in_header = False
                continue
            if not s or s.isdigit() or _SRT_TS_RE.match(s) or s.startswith("NOTE"):
                template.append({"kind": "raw", "text": line})
            else:
                idx = len(units)
                units.append(s)
                template.append({"kind": "unit", "idx": idx})
        return ParsedScript(format=detected, units=units, skeleton={"template": template})

    if detected == "ass":
        for line in raw_lines:
            if line.startswith("Dialogue:"):
                parts = line.split(",", 9)
                if len(parts) == 10:
                    prefix = ",".join(parts[:9]) + ","
                    idx = len(units)
                    units.append(parts[9])
                    template.append({"kind": "ass_dialogue", "prefix": prefix, "idx": idx})
                    continue
            template.append({"kind": "raw", "text": line})
        return ParsedScript(format="ass", units=units, skeleton={"template": template})

    # screenplay / vn_script / article: line-preserving with fenced code blocks & blank lines untouched
    in_code = False
    for line in raw_lines:
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            template.append({"kind": "raw", "text": line})
            continue
        if in_code or not s or s == "---":
            template.append({"kind": "raw", "text": line})
            continue
        if detected == "article" and s.startswith("#"):
            m = re.match(r"^(#+\s+)(.*)$", line)
            if m and m.group(2).strip():
                idx = len(units)
                units.append(m.group(2).strip())
                template.append({"kind": "prefix_unit", "prefix": m.group(1), "idx": idx})
                continue
        if detected == "screenplay" and _SLUGLINE_RE.match(s):
            template.append({"kind": "raw", "text": line})
            continue
        idx = len(units)
        units.append(s)
        template.append({"kind": "unit", "idx": idx})

    return ParsedScript(format=detected, units=units, skeleton={"template": template})


def reassemble_script(
    parsed: ParsedScript,
    rows: dict[str, str],
    expected_ids: list[str],
) -> str:
    """Reassemble translated `P001..PNNN` rows back into the exact original script format."""
    if parsed.format == "novel":
        assembled = "\n\n".join(rows[pid] for pid in expected_ids if pid in rows and rows[pid].strip())
        return assembled.strip() + "\n" if assembled.strip() else ""

    template: list[dict[str, Any]] = list(parsed.skeleton.get("template") or [])
    out_lines: list[str] = []
    for item in template:
        kind = item["kind"]
        if kind == "raw":
            out_lines.append(item["text"])
        elif kind == "unit":
            idx = int(item["idx"])
            pid = expected_ids[idx] if idx < len(expected_ids) else ""
            fallback = parsed.units[idx] if idx < len(parsed.units) else ""
            out_lines.append(rows.get(pid, fallback))
        elif kind in ("prefix_unit", "ass_dialogue"):
            idx = int(item["idx"])
            pid = expected_ids[idx] if idx < len(expected_ids) else ""
            fallback = parsed.units[idx] if idx < len(parsed.units) else ""
            out_lines.append(f"{item['prefix']}{rows.get(pid, fallback)}")
    result = "\n".join(out_lines)
    return result if result.endswith("\n") else result + "\n"
