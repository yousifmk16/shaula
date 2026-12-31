"""Symbolic Arabic morpho-syntactic agreement & micro-grammar checker.

Pure-Python high-precision ruleset (zero C extensions required on Windows / Python 3.14),
with an optional lazy hook for `camel_tools` when installed. Targets the objective
Classical/MSA grammar errors that frontier LLMs still commit most often:
- `لولا ... لربما` (invalid `لـ` attachment to `ربما`)
- `ليس ... قطّ` (past-only `قطّ` with nominal/present negation)
- `لا/لم/لن/ليس ... أيضًا` (calque of negative `not... either`)
- `صرّ على أضراسه` (`صرّ` takes `بـ`, whereas `عضّ/كزّ` takes `على`)
- `كان ... أبدًا` (future-only `أبدًا` with past-tense verb)
- `لو ... فسـ` (invalid `فـ + سـ` apodosis after `لو`)
- `فكّه المندوب` (`المندوب` = delegated, not scarred)
- `تلقيها سموّ` (masculine `سموّ` with feminine verb)
"""

from __future__ import annotations

import importlib.util
import re
from typing import Any

_DIACRITICS_RE = re.compile(r"[\u064B-\u0652\u0670\u0640]")

_MORPHO_RULES: tuple[tuple[str, re.Pattern[str], str, str], ...] = (
    (
        "ms_lawla_larubbama",
        re.compile(r"(?<![\u0621-\u064A])(?:[وف])?لولا\b.{1,80}(?<![\u0621-\u064A])لربما(?![\u0621-\u064A])"),
        "«لـ» لا تدخل على «ربما» في جواب «لولا».",
        "استبدل «لربما» بـ «لكان» أو «لأوشك».",
    ),
    (
        "ms_laysa_qatt",
        re.compile(r"(?<![\u0621-\u064A])(?:[وف])?(?:ليس|ليست|لست|لسنا)\b[^.!؟\n]{1,45}(?<![\u0621-\u064A])قط(?![\u0621-\u064A])"),
        "«قطّ» تختصّ بنفي الماضي فقط ولا تقترن بـ «ليس».",
        "استبدلها بـ «البتّة» أو «أبدًا».",
    ),
    (
        "ms_neg_aydan",
        re.compile(r"(?<![\u0621-\u064A])(?:[وف])?(?:ليس|ليست|لم|لن|لا)\b[^.!؟،؛\n]{1,45}(?<![\u0621-\u064A])(?:أيضا|ايضا)(?=[.!؟،\s»]|$)"),
        "استعمال «أيضًا» في سياق النفي ترجمة حرفية لـ (not... either).",
        "أعد الصياغة أو احذف «أيضًا» واستعمل «البتّة» أو «كذلك» فقط عند الإثبات.",
    ),
    (
        "ms_sarra_ala_adras",
        re.compile(r"(?<![\u0621-\u064A])صر\s+(?:[^\s]{0,16}\s+)?على\s+(?:أضراس|اضراس|أسنان|اسنان)"),
        "الفعل «صرّ» يتعدّى بالباء (صرّ بأضراسه)، أما «على» فللفعل «عضّ/كزّ».",
        "اكتب «صرّ بأضراسه» أو «عضّ على أضراسه».",
    ),
    (
        "ms_kana_abadan",
        re.compile(r"(?<![\u0621-\u064A])(?:كان|كانت|كنت)\b[^.!؟\n]{1,45}(?<![\u0621-\u064A])(?:أبدا|ابدا)(?![\u0621-\u064A])"),
        "«أبدًا» للزمن المستقبل فقط في الفصحى ولا تناسب الماضي.",
        "استعمل «قطّ» (لنفي الماضي) أو «دائمًا» (للإثبات).",
    ),
    (
        "ms_law_fas",
        re.compile(r"(?<![\u0621-\u064A])(?:ولو|لو)\s+[^\n.!؟]{3,50}،?\s*فس[أتين]"),
        "لا يقترن جواب «لو» بالفاء والسين في الفصحى.",
        "استعمل «مهما... فسـ» أو «لو... لـ».",
    ),
    (
        "ms_mandoub_face",
        re.compile(r"(?<![\u0621-\u064A])(?:فكه|فكها|وجهه|وجهها|خده|خدها)\s+المندوب(?![\u0621-\u064A])"),
        "«المندوب» تعني المبعوث/المفوّض لا ذو الندوب.",
        "استعمل «الموشوم بالندوب» أو «ذو الندوب».",
    ),
    (
        "ms_fem_sumuww",
        re.compile(r"(?<![\u0621-\u064A])(?:تلقيها|تقولها|تبديها|تظهرها)\s+سمو(?![\u0621-\u064A])"),
        "«سموّ» مصدر مذكر يتعارض مع الفعل المؤنث المسند إليه.",
        "راعِ التذكير أو قدّم الصفة المناسبة.",
    ),
)


def has_camel_tools() -> bool:
    """Return True if optional `camel_tools` package is installed."""
    return importlib.util.find_spec("camel_tools") is not None


def check_morpho_syntax(ar_text: str) -> list[dict[str, Any]]:
    """Scan Arabic prose for high-precision Classical/MSA morpho-syntactic errors."""
    if not ar_text.strip():
        return []
    findings: list[dict[str, Any]] = []
    for line_idx, raw_line in enumerate(ar_text.splitlines(), start=1):
        if not raw_line.strip():
            continue
        norm_line = _DIACRITICS_RE.sub("", raw_line)
        for rule_id, pat, message, suggestion in _MORPHO_RULES:
            for m in pat.finditer(norm_line):
                findings.append(
                    {
                        "id": rule_id,
                        "line": line_idx,
                        "matched": m.group(0).strip(),
                        "message": message,
                        "suggestion": suggestion,
                    }
                )
    return findings
