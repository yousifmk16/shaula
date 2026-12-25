"""End-to-end runner for the weighted multi-test `QalamEval` benchmark suite."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from qalam.eval.metrics import (
    compute_weighted_composite,
    decide_promotion,
    evaluate_craft_axis,
    evaluate_gemba_mqm,
    evaluate_litransproqa,
    evaluate_pairwise_swapped,
    run_hard_gate,
)
from qalam.eval.slices import EvalSlice, get_slices, load_slice_sources
from qalam.llm.base import LLMProvider
from qalam.llm.factory import create_provider
from qalam.models import CharacterStore, GlossaryStore, LLMMessage
from qalam.pipeline.context_filter import filter_context_for_chunk
from qalam.pipeline.engine import TranslationPipeline
from qalam.skill_harness import (
    apply_ndjson_patch,
    check_skill_workspace,
    finish_skill_workspace,
    parse_batch_files,
)


def _split_spec(spec: str) -> tuple[str, str]:
    if ":" in spec:
        p, m = spec.split(":", 1)
        return p.strip(), m.strip()
    return spec.strip(), ""


def _prepare_slice_workspace(
    pipeline: TranslationPipeline,
    eval_slice: EvalSlice,
    workdir: Path,
) -> tuple[str, str, list[str], GlossaryStore, CharacterStore]:
    source_en, source_jp, en_paras = load_slice_sources(pipeline, eval_slice)
    glossary = pipeline.load_glossary()
    characters = pipeline.load_characters()
    if eval_slice.inline_en:
        f_glossary, f_chars = GlossaryStore(), CharacterStore()
    else:
        f_glossary, f_chars = filter_context_for_chunk(source_en, source_jp, [], glossary, characters)

    workdir.mkdir(parents=True, exist_ok=True)
    ctx_lines = [f"# Qalam Context — {eval_slice.id}", ""]
    if f_chars.characters:
        ctx_lines.append("## Characters")
        for c in f_chars.characters:
            voice = f" — {c.voice_notes}" if c.voice_notes else ""
            ctx_lines.append(f"- {c.name_en} → **{c.name_ar}** ({c.gender}){voice}")
        ctx_lines.append("")
    if f_glossary.entries:
        ctx_lines.append("## Glossary")
        for e in f_glossary.entries:
            jp_part = f" | {e.jp}" if e.jp else ""
            ctx_lines.append(f"- {e.en}{jp_part} → **{e.ar}**")
        ctx_lines.append("")
    (workdir / "context.md").write_text("\n".join(ctx_lines).strip() + "\n", encoding="utf-8")

    expected_ids: list[str] = []
    input_lines: list[str] = []
    for idx, text in enumerate(en_paras, start=1):
        pid = f"P{idx:03d}"
        expected_ids.append(pid)
        input_lines.append(f"{pid} | {text.replace(chr(10), ' ')}")
    (workdir / "input.txt").write_text("\n".join(input_lines) + "\n", encoding="utf-8")
    meta = {
        "chapter_id": eval_slice.chapter_id or eval_slice.id,
        "total_paragraphs": len(expected_ids),
        "expected_ids": expected_ids,
        "batch_size": max(len(expected_ids), 1),
        "source_en": source_en,
        "source_jp": source_jp,
    }
    (workdir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return source_en, source_jp, expected_ids, f_glossary, f_chars


def _translate_slice_with_skill(
    writer: LLMProvider,
    pipeline: TranslationPipeline,
    skill_text: str,
    workdir: Path,
    out_path: Path,
    *,
    is_mock: bool = False,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    meta = json.loads((workdir / "meta.json").read_text(encoding="utf-8"))
    context_md = (workdir / "context.md").read_text(encoding="utf-8")
    input_txt = (workdir / "input.txt").read_text(encoding="utf-8")

    if is_mock:
        lines = [
            f"{pid} | نهض سوبارو متثاقلاً وتفحّص ما حوله بحذرٍ في صمتٍ عميق."
            for pid in meta["expected_ids"]
        ]
        batch_text = "\n".join(lines) + "\n"
    else:
        resp = writer.complete(
            [
                LLMMessage(role="system", content=f"{skill_text}\n\n{context_md}"),
                LLMMessage(
                    role="user",
                    content=(
                        "Translate every indexed paragraph below into `P001 | Arabic` lines "
                        "(exact order, one line per ID, no commentary):\n\n"
                        f"{input_txt}"
                    ),
                ),
            ]
        )
        batch_text = resp.content.strip() + "\n"

    (workdir / "batch_001.txt").write_text(batch_text, encoding="utf-8")
    chk = check_skill_workspace(pipeline, workdir)
    patch_file: Path | None = None
    if chk["flags"] and not is_mock:
        flagged = "\n".join(f"- {f['id']} [{f['code']}]: {f['detail']}" for f in chk["flags"])
        src_map = {ln.split("|", 1)[0].strip(): ln for ln in input_txt.splitlines() if "|" in ln}
        flagged_src = "\n".join(src_map.get(f["id"], f["id"]) for f in chk["flags"])
        presp = writer.complete(
            [
                LLMMessage(
                    role="user",
                    content=(
                        'Fix ONLY these flagged paragraph IDs. Return NDJSON lines: ["P001", "Arabic"] '
                        "with no commentary or fences.\n\n"
                        f"Flags:\n{flagged}\n\nSources:\n{flagged_src}\n\nContext:\n{context_md}"
                    ),
                )
            ]
        )
        patch_file = workdir / "fixes.ndjson"
        patch_file.write_text(presp.content.strip() + "\n", encoding="utf-8")

    fin = finish_skill_workspace(
        pipeline, workdir, out_path, patch_path=patch_file, allow_flags=True
    )
    rows = parse_batch_files(workdir)
    apply_ndjson_patch(rows, patch_file)
    return out_path.read_text(encoding="utf-8"), rows, fin


def _mock_judge_response(kind: str) -> dict[str, Any]:
    if kind == "mqm":
        return {"errors": [{"severity": "minor", "category": "style", "quote": "صمت", "reason": "mock"}], "summary": "mock"}
    if kind == "qa":
        return {"answers": [{"index": 1, "score": 8, "evidence": "mock"}]}
    return {"winner": "TIE", "reason": "mock"}


def run_skill_eval(
    pipeline: TranslationPipeline,
    *,
    run_name: str,
    suite: Literal["dev", "heldout"] = "dev",
    skill_path: Path = Path(".agents/skills/qalam-translate/SKILL.md"),
    baseline_dir: Path | None = None,
    writer_spec: str = "claude-cli:opus",
    judge_spec: str = "agy-cli:gemini-4-neon-high",
    output_root: Path = Path("exports/evals"),
    only_ids: list[str] | None = None,
    provider_override: str | None = None,
) -> dict[str, Any]:
    """Run the full weighted multi-test `QalamEval` suite and persist outputs + JSON report."""
    is_mock = provider_override == "mock"
    if is_mock:
        writer = create_provider("mock", "mock-v1")
        judge = create_provider("mock", "mock-v1")
    else:
        wp, wm = _split_spec(writer_spec)
        jp, jm = _split_spec(judge_spec)
        writer = create_provider(wp, wm)
        judge = create_provider(jp, jm)

    skill_text = skill_path.read_text(encoding="utf-8") if skill_path.exists() else ""
    run_dir = output_root / run_name
    run_dir.mkdir(parents=True, exist_ok=True)
    slices = get_slices(suite, only_ids=only_ids)

    slice_results: list[dict[str, Any]] = []
    for sl in slices:
        sdir = run_dir / sl.id
        work = sdir / "work"
        out_md = sdir / "out.md"
        en_text, jp_text, expected_ids, f_glossary, f_chars = _prepare_slice_workspace(
            pipeline, sl, work
        )
        ar_text, rows, _fin = _translate_slice_with_skill(
            writer, pipeline, skill_text, work, out_md, is_mock=is_mock
        )

        hard_gate = run_hard_gate(
            ar_text, expected_ids, rows, en_text, jp_text, f_glossary, f_chars
        )
        craft = evaluate_craft_axis(ar_text)
        if is_mock:
            mqm = {"score": 92.0, "error_counts": {"critical": 0, "major": 0, "minor": 1}, "errors": [], "summary": "mock"}
            qa = {"score": 80.0, "answers": _mock_judge_response("qa")["answers"]}
        else:
            mqm = evaluate_gemba_mqm(en_text, jp_text, ar_text, judge)
            qa = evaluate_litransproqa(en_text, jp_text, ar_text, sl.diagnostic_questions, judge)

        pairwise: dict[str, Any] | None = None
        if baseline_dir:
            base_md = baseline_dir / sl.id / "out.md"
            if base_md.exists():
                base_ar = base_md.read_text(encoding="utf-8")
                if is_mock:
                    pairwise = {"outcome": "win", "score": 100.0, "order_1": "cand", "order_2": "cand"}
                else:
                    pairwise = evaluate_pairwise_swapped(en_text, jp_text, base_ar, ar_text, judge)

        axis_scores: dict[str, float] = {
            "gemba_mqm": float(mqm["score"]),
            "litransproqa": float(qa["score"]),
            "qalam_craft": float(craft["craft_score"]),
        }
        if pairwise is not None:
            axis_scores["pairwise"] = float(pairwise["score"])
        composite = compute_weighted_composite(axis_scores)

        slice_results.append(
            {
                "slice_id": sl.id,
                "category": sl.category,
                "hard_gate": hard_gate,
                "axes": axis_scores,
                "weighted_composite": composite,
                "mqm": mqm,
                "litransproqa": qa,
                "craft": craft,
                "pairwise": pairwise,
            }
        )

    all_passed = all(r["hard_gate"]["passed"] for r in slice_results)
    n = max(len(slice_results), 1)
    avg_axes = {
        k: round(sum(r["axes"][k] for r in slice_results if k in r["axes"]) / max(sum(1 for r in slice_results if k in r["axes"]), 1), 2)
        for k in ("gemba_mqm", "litransproqa", "qalam_craft", "pairwise")
        if any(k in r["axes"] for r in slice_results)
    }
    avg_comp = round(sum(r["weighted_composite"] for r in slice_results) / n, 2)
    pw_items = [r["pairwise"] for r in slice_results if r["pairwise"] is not None]
    pw_win_rate = (
        round(sum(1 for p in pw_items if p["outcome"] == "win") / len(pw_items), 3)
        if pw_items
        else None
    )

    summary: dict[str, Any] = {
        "run_name": run_name,
        "suite": suite,
        "skill_path": str(skill_path),
        "writer": writer_spec,
        "judge": judge_spec,
        "hard_gate_passed": all_passed,
        "axes": avg_axes,
        "weighted_composite": avg_comp,
        "pairwise_win_rate": pw_win_rate,
        "slices": slice_results,
    }

    if baseline_dir and (baseline_dir / "report.json").exists():
        base_summary = json.loads((baseline_dir / "report.json").read_text(encoding="utf-8"))
        summary["promotion"] = decide_promotion(base_summary, summary)
    else:
        summary["promotion"] = {"verdict": "BASELINE LOCKED", "reasons": ["No baseline_dir provided."]}

    (run_dir / "report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary
