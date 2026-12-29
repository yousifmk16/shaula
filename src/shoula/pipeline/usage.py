"""JSONL token and cost usage ledger for Shoula projects."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def append_usage_record(
    log_path: Path,
    *,
    chapter_id: str,
    stage: str,
    provider: str,
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
    cached: bool,
    duration_ms: int,
    cost_usd: float | None = None,
) -> None:
    """Append one LLM call record to a project's usage_log.jsonl."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "chapter_id": chapter_id,
        "stage": stage,
        "provider": provider,
        "model": model,
        "input_tokens": int(input_tokens or 0),
        "output_tokens": int(output_tokens or 0),
        "cached": cached,
        "duration_ms": duration_ms,
        "cost_usd": round(float(cost_usd), 6) if cost_usd is not None else 0.0,
    }
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def summarize_usage(log_path: Path) -> dict[str, Any]:
    """Aggregate usage_log.jsonl by (stage, provider, model) and overall totals."""
    if not log_path.exists():
        return {"total_calls": 0, "cache_hits": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "groups": []}

    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    totals = {
        "total_calls": 0,
        "cache_hits": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_usd": 0.0,
    }
    for line in log_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        key = (
            str(rec.get("stage", "unknown")),
            str(rec.get("provider", "unknown")),
            str(rec.get("model", "unknown")),
        )
        g = groups.setdefault(
            key,
            {
                "stage": key[0],
                "provider": key[1],
                "model": key[2],
                "calls": 0,
                "cache_hits": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
            },
        )
        g["calls"] += 1
        totals["total_calls"] += 1
        if rec.get("cached"):
            g["cache_hits"] += 1
            totals["cache_hits"] += 1
        else:
            in_t = int(rec.get("input_tokens") or 0)
            out_t = int(rec.get("output_tokens") or 0)
            c_usd = float(rec.get("cost_usd") or 0.0)
            g["input_tokens"] += in_t
            g["output_tokens"] += out_t
            g["cost_usd"] += c_usd
            totals["input_tokens"] += in_t
            totals["output_tokens"] += out_t
            totals["cost_usd"] += c_usd

    totals["cost_usd"] = round(totals["cost_usd"], 6)
    group_list = []
    for g in sorted(groups.values(), key=lambda x: (x["stage"], x["provider"])):
        g["cost_usd"] = round(g["cost_usd"], 6)
        group_list.append(g)
    return {**totals, "groups": group_list}
