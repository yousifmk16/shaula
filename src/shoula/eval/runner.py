"""End-to-end runner for the weighted multi-test `ShoulaEval` benchmark suite."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Literal

from shoula.engines.balagha import extract_balagha_anchors
from shoula.engines.character_graph import extract_character_state_graph
from shoula.engines.comprehension import extract_comprehension_anchors
from shoula.engines.emotion_cadence import analyze_scene_emotion_cadence
from shoula.engines.error_trap_memory import retrieve_error_traps
from shoula.engines.meaning_gate import run_consensus_meaning_polish
from shoula.engines.skopos import profile_genre_skopos
from shoula.engines.style_memory import retrieve_style_exemplars
from shoula.eval.metrics import (
    compute_weighted_composite,
    decide_promotion,
    evaluate_craft_axis,
    evaluate_gemba_mqm,
    evaluate_litransproqa,
    evaluate_pairwise_swapped,
    run_hard_gate,
)
from shoula.eval.slices import EvalSlice, get_slices, load_slice_sources
from shoula.formats import format_guidance_note, parse_script
from shoula.llm.base import LLMProvider
from shoula.llm.factory import create_provider
from shoula.models import CharacterStore, GlossaryStore, LLMMessage
from shoula.pipeline.context_filter import filter_context_for_chunk
from shoula.pipeline.engine import TranslationPipeline
from shoula.skill_harness import (
    _build_style_policy_lines,
    apply_ndjson_patch,
    check_skill_workspace,
    critic_flag_paragraphs,
    diagnose_scene_defects,
    finish_skill_workspace,
    generate_literary_brief,
    parse_batch_files,
    polish_scene_with_notes,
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
    *,
    brief_provider: LLMProvider | None = None,
    include_rich_context: bool = False,
    engine_emotion: str | None = None,
    engine_balagha: str | None = None,
    engine_skopos: str | None = None,
    engine_rag: str | None = None,
    engine_traps: str | None = None,
    engine_chargraph: str | None = None,
    engine_comprehension: str | None = None,
    is_mock: bool = False,
) -> tuple[str, str, list[str], GlossaryStore, CharacterStore]:
    source_en, source_jp, en_paras = load_slice_sources(pipeline, eval_slice)
    parsed = parse_script(source_en, fmt=eval_slice.script_format) if eval_slice.script_format != "auto" else None
    detected_fmt = parsed.format if parsed else "novel"
    unit_list = parsed.units if parsed else en_paras
    glossary = pipeline.load_glossary()
    characters = pipeline.load_characters()
    if eval_slice.inline_en:
        f_glossary, f_chars = GlossaryStore(), CharacterStore()
    else:
        f_glossary, f_chars = filter_context_for_chunk(source_en, source_jp, [], glossary, characters)

    workdir.mkdir(parents=True, exist_ok=True)
    ctx_lines = [f"# Shoula Context — {eval_slice.id}", ""]
    fmt_note = format_guidance_note(detected_fmt)
    policy_lines = _build_style_policy_lines(
        pipeline.load_config(),
        list(unit_list),
        detected_fmt,
        is_jp_novel=not bool(eval_slice.inline_en),
    )
    if fmt_note or policy_lines:
        ctx_lines.append("## Format & Style Policy")
        if fmt_note:
            ctx_lines.append(f"- {fmt_note}")
        ctx_lines.extend(policy_lines)
        ctx_lines.append("")
    if f_chars.characters:
        ctx_lines.append("## Characters")
        for c in f_chars.characters:
            voice = f" — {c.voice_notes}" if c.voice_notes else ""
            ctx_lines.append(f"- {c.name_en} → **{c.name_ar}** ({c.gender}){voice}")
            if include_rich_context and c.address_map:
                addr_str = "; ".join(f"{k}: {v}" for k, v in list(c.address_map.items())[:6])
                ctx_lines.append(f"  - Address map: {addr_str}")
        ctx_lines.append("")
    if f_glossary.entries:
        ctx_lines.append("## Glossary")
        for e in f_glossary.entries:
            jp_part = f" | {e.jp}" if e.jp else ""
            ctx_lines.append(f"- {e.en}{jp_part} → **{e.ar}**")
        ctx_lines.append("")
    context_md = "\n".join(ctx_lines).strip() + "\n"

    if include_rich_context and brief_provider is not None:
        if is_mock:
            brief = "- Keep character genders consistent.\n- Avoid literal English calques."
        else:
            brief = generate_literary_brief(source_en, source_jp, context_md, brief_provider)
        (workdir / "brief.md").write_text(brief + "\n", encoding="utf-8")
        context_md = context_md.rstrip() + f"\n\n## Pre-Translation Literary Brief\n{brief}\n"

    if engine_emotion and brief_provider is not None:
        emo_mode = "rhythm_only" if engine_emotion == "rhythm_only" else "card"
        if is_mock:
            emo_text = "- Emotional Arc: tense → sharp peak.\n- Prose Cadence: clipped verbs."
        else:
            emo_text = analyze_scene_emotion_cadence(
                source_en, source_jp, brief_provider, mode=emo_mode
            )
        if emo_text:
            (workdir / "emotion_cadence.md").write_text(emo_text + "\n", encoding="utf-8")
            context_md = context_md.rstrip() + f"\n\n## Scene Emotion & Cadence\n{emo_text}\n"

    if engine_balagha and brief_provider is not None:
        bal_mode = "minimal" if engine_balagha == "minimal" else "anchors"
        if is_mock:
            bal_text = '- "broke the ice" → بدّد الجمود'
        else:
            bal_text = extract_balagha_anchors(
                source_en, source_jp, brief_provider, mode=bal_mode
            )
        if bal_text:
            (workdir / "balagha.md").write_text(bal_text + "\n", encoding="utf-8")
            context_md = context_md.rstrip() + f"\n\n## Balagha & Figurative Anchors\n{bal_text}\n"

    if engine_skopos and brief_provider is not None:
        sk_mode = "register_only" if engine_skopos == "register_only" else "profile"
        if is_mock:
            sk_text = "- Genre & POV: dark fantasy, 3rd person.\n- Target Register: kinetic Literary MSA."
        else:
            sk_text = profile_genre_skopos(source_en, source_jp, brief_provider, mode=sk_mode)
        if sk_text:
            (workdir / "skopos.md").write_text(sk_text + "\n", encoding="utf-8")
            context_md = context_md.rstrip() + f"\n\n## Genre & Skopos Profile\n{sk_text}\n"

    if engine_rag:
        rag_mode = "motifs" if engine_rag == "motifs" else "fewshot"
        rag_text = retrieve_style_exemplars(
            source_en,
            project_dir=pipeline.project_dir,
            mode=rag_mode,
        )
        if rag_text:
            (workdir / "style_memory.md").write_text(rag_text + "\n", encoding="utf-8")
            context_md = context_md.rstrip() + f"\n\n## Style & Motif Exemplars\n{rag_text}\n"

    if engine_traps:
        trap_mode = "minimal" if engine_traps == "minimal" else "targeted"
        trap_text = retrieve_error_traps(
            source_en,
            project_dir=pipeline.project_dir,
            mode=trap_mode,
        )
        if trap_text:
            (workdir / "error_traps.md").write_text(trap_text + "\n", encoding="utf-8")
            context_md = context_md.rstrip() + f"\n\n## Known Error Traps (Avoid)\n{trap_text}\n"

    if engine_chargraph and brief_provider is not None:
        cg_mode = "relations_only" if engine_chargraph == "relations_only" else "graph"
        if is_mock:
            cg_text = "- Subaru → Rem [wary]: حذر ولطف\n- Patrasche (مؤنث): صامتة وحذرة"
            cg_state: dict[str, Any] = {
                "present": [{"name": "Patrasche", "gender": "مؤنث", "state": "صامتة وحذرة"}],
                "edges": [{"from": "Subaru", "to": "Rem", "stance": "wary", "register": "حذر ولطف"}],
            }
        else:
            cg_text, cg_state = extract_character_state_graph(
                source_en, source_jp, f_chars, brief_provider, mode=cg_mode
            )
        if cg_text:
            (workdir / "character_graph.md").write_text(cg_text + "\n", encoding="utf-8")
            (workdir / "character_state.json").write_text(
                json.dumps(cg_state, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            context_md = context_md.rstrip() + f"\n\n## Dynamic Character-State & Relationship Graph\n{cg_text}\n"

    if engine_comprehension and brief_provider is not None:
        cp_mode = "referents_only" if engine_comprehension == "referents_only" else "full"
        if is_mock:
            cp_text = '- P001: "she" → Ram, NOT Emilia.'
        else:
            cp_text = extract_comprehension_anchors(
                source_en, source_jp, brief_provider, mode=cp_mode
            )
        if cp_text:
            (workdir / "comprehension.md").write_text(cp_text + "\n", encoding="utf-8")
            context_md = context_md.rstrip() + f"\n\n## Comprehension & JP-Anchor Alerts\n{cp_text}\n"

    (workdir / "context.md").write_text(context_md, encoding="utf-8")

    jp_paras = source_jp.split("\n\n") if source_jp.strip() else []
    use_inline_jp = bool(
        include_rich_context and detected_fmt == "novel" and unit_list and jp_paras and len(jp_paras) == len(unit_list)
    )
    expected_ids: list[str] = []
    input_lines: list[str] = []
    for idx, text in enumerate(unit_list, start=1):
        pid = f"P{idx:03d}"
        expected_ids.append(pid)
        line = f"{pid} | {text.replace(chr(10), ' ')}"
        if use_inline_jp:
            jp_line = jp_paras[idx - 1].replace("\n", " ")
            if len(jp_line) <= 260:
                line += f" || JP: {jp_line}"
        input_lines.append(line)
    (workdir / "input.txt").write_text("\n".join(input_lines) + "\n", encoding="utf-8")
    meta = {
        "chapter_id": eval_slice.chapter_id or eval_slice.id,
        "script_format": detected_fmt,
        "total_paragraphs": len(expected_ids),
        "expected_ids": expected_ids,
        "source_units": list(unit_list),
        "skeleton": parsed.skeleton if (parsed and detected_fmt != "novel") else {},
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
    strict_style_guards: bool = False,
    critic_provider: LLMProvider | None = None,
    scene_polish_provider: LLMProvider | None = None,
    meaning_gate_provider: LLMProvider | None = None,
    source_batch_path: Path | None = None,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    meta = json.loads((workdir / "meta.json").read_text(encoding="utf-8"))
    context_md = (workdir / "context.md").read_text(encoding="utf-8")
    input_txt = (workdir / "input.txt").read_text(encoding="utf-8")

    if source_batch_path is not None and source_batch_path.exists():
        batch_text = source_batch_path.read_text(encoding="utf-8")
    elif is_mock:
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
    if scene_polish_provider is not None and not is_mock:
        cur_rows = parse_batch_files(workdir)
        notes = diagnose_scene_defects(input_txt, cur_rows, context_md, scene_polish_provider)
        (workdir / "scene_notes.md").write_text(notes + "\n", encoding="utf-8")
        if notes.strip() and notes.strip().upper() != "CLEAN":
            polished = polish_scene_with_notes(
                input_txt,
                cur_rows,
                list(meta["expected_ids"]),
                context_md,
                notes,
                skill_text,
                writer,
            )
            polished_txt = "\n".join(
                f"{pid} | {polished[pid]}" for pid in meta["expected_ids"] if polished.get(pid, "").strip()
            )
            (workdir / "batch_001.txt").write_text(polished_txt + "\n", encoding="utf-8")
    if meaning_gate_provider is not None and not is_mock:
        cur_rows = parse_batch_files(workdir)
        polished, mg_info = run_consensus_meaning_polish(
            input_txt,
            str(meta.get("source_en", "")),
            str(meta.get("source_jp", "")),
            cur_rows,
            list(meta["expected_ids"]),
            context_md,
            skill_text,
            meaning_gate_provider,
            writer,
        )
        (workdir / "meaning_gate.json").write_text(
            json.dumps(mg_info, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if mg_info.get("triggered"):
            polished_txt = "\n".join(
                f"{pid} | {polished[pid]}"
                for pid in meta["expected_ids"]
                if polished.get(pid, "").strip()
            )
            (workdir / "batch_001.txt").write_text(polished_txt + "\n", encoding="utf-8")
    chk = check_skill_workspace(pipeline, workdir, strict_style_guards=strict_style_guards)
    all_flags = list(chk["flags"])
    if critic_provider is not None and not is_mock:
        cur_rows = parse_batch_files(workdir)
        c_flags = critic_flag_paragraphs(input_txt, cur_rows, context_md, critic_provider, max_flags=4)
        (workdir / "critic_flags.json").write_text(
            json.dumps(c_flags, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        seen_ids = {f["id"] for f in all_flags}
        for cf in c_flags:
            if cf["id"] not in seen_ids:
                all_flags.append(cf)
                seen_ids.add(cf["id"])
    patch_file: Path | None = None
    if all_flags and not is_mock:
        cur_rows = parse_batch_files(workdir)
        flagged = "\n".join(f"- {f['id']} [{f['code']}]: {f['detail']}" for f in all_flags)
        src_map = {ln.split("|", 1)[0].strip(): ln for ln in input_txt.splitlines() if "|" in ln}
        flagged_src = "\n".join(src_map.get(f["id"], f["id"]) for f in all_flags)
        flagged_ar = "\n".join(f"{f['id']} | {cur_rows.get(f['id'], '')}" for f in all_flags)
        presp = writer.complete(
            [
                LLMMessage(
                    role="user",
                    content=(
                        'Fix ONLY these flagged paragraph IDs. Return NDJSON lines: ["P001", "Arabic"] '
                        "with no commentary or fences.\n\n"
                        f"Flags:\n{flagged}\n\nSources:\n{flagged_src}\n\n"
                        f"Current Arabic Draft:\n{flagged_ar}\n\nContext:\n{context_md}"
                    ),
                )
            ]
        )
        patch_lines = [
            ln for ln in presp.content.splitlines() if ln.strip() and not ln.strip().startswith("```")
        ]
        patch_file = workdir / "fixes.ndjson"
        patch_file.write_text("\n".join(patch_lines).strip() + "\n", encoding="utf-8")

    fin = finish_skill_workspace(
        pipeline,
        workdir,
        out_path,
        patch_path=patch_file,
        allow_flags=True,
        strict_style_guards=strict_style_guards,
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
    suite: Literal["dev", "heldout", "scripts"] = "dev",
    skill_path: Path = Path(".agents/skills/shoula-translate/SKILL.md"),
    baseline_dir: Path | None = None,
    writer_spec: str = "claude-cli:claude-opus-5-6",
    judge_spec: str = "agy-cli:gemini-4-neon-high",
    brief_spec: str | None = None,
    critic_patch_spec: str | None = None,
    scene_polish_spec: str | None = None,
    engine_emotion: str | None = None,
    engine_balagha: str | None = None,
    engine_skopos: str | None = None,
    engine_rag: str | None = None,
    engine_traps: str | None = None,
    engine_chargraph: str | None = None,
    engine_comprehension: str | None = None,
    meaning_gate_polish: bool = False,
    strict_style_guards: bool = False,
    reuse_drafts_from: Path | None = None,
    output_root: Path = Path("exports/evals"),
    only_ids: list[str] | None = None,
    provider_override: str | None = None,
) -> dict[str, Any]:
    """Run the full weighted multi-test `ShoulaEval` suite and persist outputs + JSON report."""
    is_mock = provider_override == "mock"
    brief_provider: LLMProvider | None = None
    critic_provider: LLMProvider | None = None
    scene_polish_provider: LLMProvider | None = None
    if is_mock:
        writer = create_provider("mock", "mock-v1")
        judge = create_provider("mock", "mock-v1")
        if brief_spec:
            brief_provider = create_provider("mock", "mock-v1")
        if critic_patch_spec:
            critic_provider = create_provider("mock", "mock-v1")
        if scene_polish_spec:
            scene_polish_provider = create_provider("mock", "mock-v1")
    else:
        wp, wm = _split_spec(writer_spec)
        jp, jm = _split_spec(judge_spec)
        writer = create_provider(wp, wm)
        judge = create_provider(jp, jm)
        if brief_spec:
            bp, bm = _split_spec(brief_spec)
            brief_provider = create_provider(bp, bm)
        if critic_patch_spec:
            cp, cm = _split_spec(critic_patch_spec)
            critic_provider = create_provider(cp, cm)
        if scene_polish_spec:
            sp, sm = _split_spec(scene_polish_spec)
            scene_polish_provider = create_provider(sp, sm)

    skill_text = skill_path.read_text(encoding="utf-8") if skill_path.exists() else ""
    run_dir = output_root / run_name
    run_dir.mkdir(parents=True, exist_ok=True)
    slices = get_slices(suite, only_ids=only_ids)

    base_report_slices: dict[str, dict[str, Any]] = {}
    if baseline_dir and (baseline_dir / "report.json").exists():
        _base_rep = json.loads((baseline_dir / "report.json").read_text(encoding="utf-8"))
        for bs in list(_base_rep.get("slices") or []):
            if isinstance(bs, dict) and bs.get("slice_id"):
                base_report_slices[str(bs["slice_id"])] = bs

    slice_results: list[dict[str, Any]] = []
    for sl in slices:
        sdir = run_dir / sl.id
        work = sdir / "work"
        out_md = sdir / "out.md"
        reused_batch: Path | None = None
        if reuse_drafts_from and (reuse_drafts_from / sl.id / "work" / "batch_001.txt").exists():
            src_work = reuse_drafts_from / sl.id / "work"
            work.mkdir(parents=True, exist_ok=True)
            for fname in ("context.md", "input.txt", "meta.json", "brief.md"):
                src_f = src_work / fname
                if src_f.exists():
                    shutil.copy2(src_f, work / fname)
            reused_batch = src_work / "batch_001.txt"
            meta_reused = json.loads((work / "meta.json").read_text(encoding="utf-8"))
            en_text = str(meta_reused.get("source_en", ""))
            jp_text = str(meta_reused.get("source_jp", ""))
            expected_ids = list(meta_reused.get("expected_ids") or [])
            if sl.inline_en:
                f_glossary, f_chars = GlossaryStore(), CharacterStore()
            else:
                f_glossary, f_chars = filter_context_for_chunk(
                    en_text, jp_text, [], pipeline.load_glossary(), pipeline.load_characters()
                )
        else:
            en_text, jp_text, expected_ids, f_glossary, f_chars = _prepare_slice_workspace(
                pipeline,
                sl,
                work,
                brief_provider=brief_provider,
                include_rich_context=bool(brief_spec),
                engine_emotion=engine_emotion,
                engine_balagha=engine_balagha,
                engine_skopos=engine_skopos,
                engine_rag=engine_rag,
                engine_traps=engine_traps,
                engine_chargraph=engine_chargraph,
                engine_comprehension=engine_comprehension,
                is_mock=is_mock,
            )
        ar_text, rows, fin = _translate_slice_with_skill(
            writer,
            pipeline,
            skill_text,
            work,
            out_md,
            is_mock=is_mock,
            strict_style_guards=strict_style_guards,
            critic_provider=critic_provider,
            scene_polish_provider=scene_polish_provider,
            meaning_gate_provider=(judge if meaning_gate_polish else None),
            source_batch_path=reused_batch,
        )

        meta_slice = json.loads((work / "meta.json").read_text(encoding="utf-8"))
        hard_gate = run_hard_gate(
            ar_text,
            expected_ids,
            rows,
            en_text,
            jp_text,
            f_glossary,
            f_chars,
            source_units=list(meta_slice.get("source_units") or []) if meta_slice.get("script_format") != "novel" else None,
        )
        craft = evaluate_craft_axis(ar_text)
        base_md = (baseline_dir / sl.id / "out.md") if baseline_dir else None
        base_ar = base_md.read_text(encoding="utf-8") if (base_md and base_md.exists()) else None
        identical_to_base = (
            base_ar is not None
            and ar_text.strip() == base_ar.strip()
            and sl.id in base_report_slices
        )

        pairwise: dict[str, Any] | None = None
        if identical_to_base:
            mqm = base_report_slices[sl.id]["mqm"]
            qa = base_report_slices[sl.id]["litransproqa"]
            pairwise = {"outcome": "tie", "score": 50.0, "order_1": "tie", "order_2": "tie"}
        else:
            if is_mock:
                mqm = {"score": 92.0, "error_counts": {"critical": 0, "major": 0, "minor": 1}, "errors": [], "summary": "mock"}
                qa = {"score": 80.0, "answers": _mock_judge_response("qa")["answers"]}
            else:
                mqm = evaluate_gemba_mqm(en_text, jp_text, ar_text, judge)
                qa = evaluate_litransproqa(en_text, jp_text, ar_text, sl.diagnostic_questions, judge)

            if base_ar is not None:
                if is_mock:
                    pairwise = {"outcome": "win", "score": 100.0, "order_1": "cand", "order_2": "cand"}
                else:
                    pairwise = evaluate_pairwise_swapped(en_text, jp_text, base_ar, ar_text, judge)

        axis_scores: dict[str, float] = {
            "gemba_mqm": float(mqm["score"]),
            "litransproqa": float(qa["score"]),
            "shoula_craft": float(craft["craft_score"]),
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
                "patched_count": int(fin.get("patched", 0)),
            }
        )

    all_passed = all(r["hard_gate"]["passed"] for r in slice_results)
    n = max(len(slice_results), 1)
    avg_axes = {
        k: round(sum(r["axes"][k] for r in slice_results if k in r["axes"]) / max(sum(1 for r in slice_results if k in r["axes"]), 1), 2)
        for k in ("gemba_mqm", "litransproqa", "shoula_craft", "pairwise")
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
        "brief_model": brief_spec,
        "critic_patch_model": critic_patch_spec,
        "scene_polish_model": scene_polish_spec,
        "engine_emotion": engine_emotion,
        "engine_balagha": engine_balagha,
        "engine_skopos": engine_skopos,
        "engine_rag": engine_rag,
        "engine_traps": engine_traps,
        "engine_chargraph": engine_chargraph,
        "engine_comprehension": engine_comprehension,
        "meaning_gate_polish": meaning_gate_polish,
        "reuse_drafts_from": str(reuse_drafts_from) if reuse_drafts_from else None,
        "strict_style_guards": strict_style_guards,
        "patched_count": sum(int(r.get("patched_count", 0)) for r in slice_results),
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
