"""Engine #5: Self-Evolving Error-Trap Memory (Judge-to-Memory Backprop).

Mines recurring critical/major GEMBA-MQM errors from `ShoulaEval` reports into
structured, trigger-indexed traps (`error_traps.yaml`), and retrieves ONLY the
traps whose English triggers appear in the current scene.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Literal

import yaml

TrapMode = Literal["targeted", "minimal"]

_BUILTIN_PATH = Path(__file__).parent / "error_traps.yaml"
_STOP_WORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "were", "was",
        "are", "but", "not", "you", "your", "she", "her", "his", "him",
        "they", "their", "them", "had", "has", "have", "into", "over",
    }
)


def load_error_traps(project_dir: Path | None = None) -> list[dict[str, Any]]:
    """Load built-in traps and merge optional `project_dir/error_traps.yaml` (deduped by id)."""
    seen: set[str] = set()
    entries: list[dict[str, Any]] = []
    for path in (_BUILTIN_PATH, (project_dir / "error_traps.yaml") if project_dir else None):
        if path is None or not path.exists():
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for item in data.get("traps") or []:
            if not isinstance(item, dict):
                continue
            tid = str(item.get("id", "")).strip()
            if not tid or tid in seen:
                continue
            seen.add(tid)
            entries.append(item)
    return entries


def retrieve_error_traps(
    en_text: str,
    *,
    project_dir: Path | None = None,
    top_k: int = 4,
    mode: TrapMode = "targeted",
) -> str:
    """Retrieve ONLY error traps triggered by keywords/phrases inside `en_text`."""
    if not en_text.strip():
        return ""
    traps = load_error_traps(project_dir=project_dir)
    if not traps:
        return ""

    low = en_text.lower()
    scored: list[tuple[int, dict[str, Any]]] = []
    for trap in traps:
        triggers = [str(t).strip().lower() for t in (trap.get("triggers") or []) if str(t).strip()]
        hits = 0
        for trig in triggers:
            if " " in trig:
                if trig in low:
                    hits += 2
            else:
                if re.search(rf"\b{re.escape(trig)}\b", low):
                    hits += 1
        if hits > 0:
            scored.append((hits, trap))

    if not scored:
        return ""

    scored.sort(key=lambda item: item[0], reverse=True)
    limit = 3 if mode == "minimal" else max(1, top_k)
    max_chars = 260 if mode == "minimal" else 480

    lines: list[str] = []
    for _, trap in scored[:limit]:
        bad = str(trap.get("bad_ar", "")).strip()
        better = str(trap.get("better_ar", "")).strip()
        rule = str(trap.get("rule", "")).strip()
        if not bad:
            continue
        if mode == "minimal":
            lines.append(f"- NO «{bad}» → «{better}»")
        else:
            rule_part = f" ({rule})" if rule else ""
            lines.append(f"- Avoid «{bad}» → use «{better}»{rule_part}")

    chosen: list[str] = []
    cur_len = 0
    for line in lines:
        extra = len(line) + (1 if chosen else 0)
        if chosen and cur_len + extra > max_chars:
            break
        if not chosen and len(line) > max_chars:
            # Trim single oversized bullet cleanly at a word boundary
            cut = line[:max_chars].rsplit(" ", 1)[0].rstrip("،؛:,(")
            chosen.append(cut if cut else line[:max_chars])
            break
        chosen.append(line)
        cur_len += extra
    return "\n".join(chosen).strip()


def _extract_triggers(reason: str) -> list[str]:
    quoted = re.findall(r"['\"]([A-Za-z][A-Za-z\s'-]{2,24})['\"]", reason)
    out: list[str] = []
    seen: set[str] = set()
    for q in quoted:
        tok = q.strip().lower()
        if tok and tok not in _STOP_WORDS and tok not in seen:
            seen.add(tok)
            out.append(tok)
        if len(out) >= 4:
            break
    if not out:
        words = re.findall(r"\b[A-Za-z]{4,}\b", reason.lower())
        for w in words:
            if w not in _STOP_WORDS and w not in seen and w not in {
                "arabic", "english", "calque", "error", "grammar", "literal",
                "syntax", "gender", "agreement", "major", "critical", "prefer",
            }:
                seen.add(w)
                out.append(w)
            if len(out) >= 3:
                break
    return out


def harvest_traps_from_reports(eval_root: Path, *, max_traps: int = 20) -> list[dict[str, Any]]:
    """Aggregate recurring major/critical GEMBA-MQM errors from `eval_root/**/report.json`."""
    counts: Counter[tuple[str, str]] = Counter()
    reasons_by_key: dict[tuple[str, str], list[str]] = defaultdict(list)

    for rep_path in sorted(eval_root.glob("**/report.json")):
        try:
            data = json.loads(rep_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for sl in data.get("slices") or []:
            for err in (sl.get("mqm") or {}).get("errors") or []:
                sev = str(err.get("severity", "")).strip().lower()
                if sev not in ("critical", "major"):
                    continue
                cat = str(err.get("category", "other")).strip().lower() or "other"
                quote = re.sub(r"\s+", " ", str(err.get("quote", "")).strip())
                reason = re.sub(r"\s+", " ", str(err.get("reason", "")).strip())
                if not quote or len(quote) < 4:
                    continue
                key = (cat, quote[:80])
                counts[key] += 1
                if reason:
                    reasons_by_key[key].append(reason)

    harvested: list[dict[str, Any]] = []
    for idx, ((cat, quote), cnt) in enumerate(counts.most_common(max_traps), start=1):
        reason = reasons_by_key[(cat, quote)][0] if reasons_by_key[(cat, quote)] else ""
        slug = re.sub(r"[^a-z0-9]+", "_", cat).strip("_") or "mqm"
        harvested.append(
            {
                "id": f"learned_{slug}_{idx:02d}",
                "category": cat,
                "count": cnt,
                "triggers": _extract_triggers(reason),
                "bad_ar": quote,
                "better_ar": "rephrase idiomatically",
                "rule": reason[:140],
            }
        )
    return harvested


def save_learned_traps(project_dir: Path, traps: list[dict[str, Any]]) -> Path:
    """Merge harvested traps into `project_dir/error_traps.yaml` without overwriting existing IDs."""
    out_path = project_dir / "error_traps.yaml"
    existing_items: list[dict[str, Any]] = []
    if out_path.exists():
        data = yaml.safe_load(out_path.read_text(encoding="utf-8")) or {}
        existing_items = list(data.get("traps") or [])
    existing_ids = {str(t.get("id", "")).strip() for t in existing_items if isinstance(t, dict)}
    existing_bad = {str(t.get("bad_ar", "")).strip() for t in existing_items if isinstance(t, dict)}

    for trap in traps:
        tid = str(trap.get("id", "")).strip()
        bad = str(trap.get("bad_ar", "")).strip()
        if not tid or tid in existing_ids or (bad and bad in existing_bad):
            continue
        existing_items.append(trap)
        existing_ids.add(tid)
        if bad:
            existing_bad.add(bad)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        yaml.safe_dump({"traps": existing_items}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return out_path
