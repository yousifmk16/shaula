"""Inline Balāgha & Anti-‘Aranjiyyah Copilot for human translators.

Always runs instant offline checks (`lint_arabic_text` + `check_morpho_syntax`).
When an optional `LLMProvider` is supplied, also requests three structured
Classical/Literary Arabic rewrites (`crisp`, `elevated`, `faithful`).
"""

from __future__ import annotations

import json
import re
from typing import Any

from shoula.llm.base import LLMProvider
from shoula.models import LLMMessage
from shoula.style.linter import lint_arabic_text
from shoula.style.morpho_syntax import check_morpho_syntax

_REWRITE_SYSTEM = (
    "You are an expert Arabic literary editor following Anti-‘Aranjiyyah principles "
    "(مكافحة العرنجية): natural Arabic verb-led syntax, zero English calques, and "
    "flawless Classical/MSA agreement. Return ONLY a JSON object with keys: "
    "crisp, elevated, faithful, notes."
)


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def suggest_balagha_rewrites(
    ar_text: str,
    *,
    en_source: str = "",
    provider: LLMProvider | None = None,
) -> dict[str, Any]:
    """Run offline QA diagnostics and optional LLM-backed Balāgha rewrite alternatives."""
    clean_ar = ar_text.strip()
    lint_report = lint_arabic_text(clean_ar)
    morpho_findings = check_morpho_syntax(clean_ar)

    lint_items = [
        {
            "rule_id": f.rule_id,
            "severity": f.severity,
            "matched": f.matched_text,
            "suggestion": f.suggestion,
            "line": f.line,
        }
        for f in lint_report.findings
    ]

    result: dict[str, Any] = {
        "aranjiyyah_score": lint_report.score,
        "lint_findings": lint_items,
        "morpho_findings": morpho_findings,
        "suggestions": {
            "crisp": "",
            "elevated": "",
            "faithful": "",
            "notes": "",
        },
        "provider_used": None,
    }

    if provider is None or not clean_ar:
        return result

    issues_summary = "\n".join(
        [f"- [lint:{i['rule_id']}] {i['matched']} → {i['suggestion']}" for i in lint_items[:6]]
        + [f"- [morpho:{m['id']}] {m['matched']} → {m['suggestion']}" for m in morpho_findings[:6]]
    )
    user_prompt = (
        f"English Source:\n{en_source.strip() or '(not provided)'}\n\n"
        f"Current Arabic Draft:\n{clean_ar}\n\n"
        f"Detected Issues:\n{issues_summary or '(none)'}\n\n"
        "Return JSON with:\n"
        '- "crisp": tight, punchy Arabic prose\n'
        '- "elevated": richer classical Balāgha register\n'
        '- "faithful": closest to source nuance without calques\n'
        '- "notes": brief 1-sentence explanation in Arabic'
    )
    resp = provider.complete(
        [
            LLMMessage(role="system", content=_REWRITE_SYSTEM),
            LLMMessage(role="user", content=user_prompt),
        ],
        temperature=0.3,
        max_tokens=900,
        json_mode=True,
    )
    result["provider_used"] = f"{provider.provider_name}:{provider.model}"
    parsed = _extract_json_object(resp.content)
    if parsed:
        result["suggestions"] = {
            "crisp": str(parsed.get("crisp", "")).strip(),
            "elevated": str(parsed.get("elevated", "")).strip(),
            "faithful": str(parsed.get("faithful", "")).strip(),
            "notes": str(parsed.get("notes", "")).strip(),
        }
    else:
        # Preserve raw output gracefully if provider returned prose instead of JSON
        result["suggestions"]["crisp"] = resp.content.strip()
    return result
