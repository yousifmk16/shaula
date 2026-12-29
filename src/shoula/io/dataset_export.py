"""Export Shoula translations as Hugging Face `datasets`-compatible JSONL files (SFT & DPO)."""

from __future__ import annotations

import json
from pathlib import Path

from shoula.models import QAReport
from shoula.pipeline.engine import TranslationPipeline, split_paragraphs


def export_hf_dataset(
    pipeline: TranslationPipeline,
    output_dir: Path,
) -> dict[str, Path | int]:
    """Write ``sft_parallel.jsonl`` and ``dpo_preferences.jsonl`` from translated chapters.

    Compatible with ``datasets.load_dataset("json", data_files=...)`` and TRL
    ``SFTTrainer`` / ``DPOTrainer`` workflows.
    """
    config = pipeline.load_config()
    output_dir.mkdir(parents=True, exist_ok=True)
    sft_path = output_dir / "sft_parallel.jsonl"
    dpo_path = output_dir / "dpo_preferences.jsonl"

    sft_count = 0
    dpo_count = 0

    with (
        sft_path.open("w", encoding="utf-8") as sft_fh,
        dpo_path.open("w", encoding="utf-8") as dpo_fh,
    ):
        for cid in pipeline.list_chapters():
            cdir = pipeline.chapter_dir(cid)
            final_path = cdir / "final.md"
            if not final_path.exists():
                continue

            source_en = (
                (cdir / "source_en.txt").read_text(encoding="utf-8").strip()
                if (cdir / "source_en.txt").exists()
                else ""
            )
            source_jp = (
                (cdir / "source_jp.txt").read_text(encoding="utf-8").strip()
                if (cdir / "source_jp.txt").exists()
                else ""
            )
            final_text = final_path.read_text(encoding="utf-8").strip()
            draft_path = cdir / "draft.md"
            draft_text = draft_path.read_text(encoding="utf-8").strip() if draft_path.exists() else ""

            title_ar = cid
            analysis_path = cdir / "analysis.json"
            if analysis_path.exists():
                try:
                    adata = json.loads(analysis_path.read_text(encoding="utf-8"))
                    title_ar = str(adata.get("chapter_title_ar") or cid)
                except (OSError, json.JSONDecodeError):
                    pass

            aranjiyyah_score: int | None = None
            mqm_scores: dict[str, int] = {}
            qa_path = cdir / "qa_report.json"
            if qa_path.exists():
                try:
                    report = QAReport.model_validate(json.loads(qa_path.read_text(encoding="utf-8")))
                    aranjiyyah_score = report.lint_after.score
                    mqm_scores = report.mqm_scores
                except (OSError, ValueError):
                    pass

            sft_record = {
                "project": pipeline.slug,
                "chapter_id": cid,
                "title_ar": title_ar,
                "source_en": source_en,
                "source_jp": source_jp,
                "translation_ar": final_text,
                "tone": config.tone,
                "aranjiyyah_score": aranjiyyah_score,
                "mqm_scores": mqm_scores,
            }
            sft_fh.write(json.dumps(sft_record, ensure_ascii=False) + "\n")
            sft_count += 1

            # Emit DPO preference pairs for paragraphs improved by Pass 3 TEaR/Anti-‘Aranjiyyah
            if draft_text and draft_text != final_text:
                draft_paras = split_paragraphs(draft_text)
                final_paras = split_paragraphs(final_text)
                for idx in range(min(len(draft_paras), len(final_paras))):
                    dp = draft_paras[idx]
                    fp = final_paras[idx]
                    if dp != fp and dp and fp:
                        dpo_record = {
                            "project": pipeline.slug,
                            "chapter_id": cid,
                            "paragraph_index": idx + 1,
                            "prompt": (
                                f"نقّح الترجمة العربية الروائية التالية (نبرة: {config.tone}) "
                                "لتكون فصحى أدبية أصيلة خالية من العرنجية وبترقيم عربي سليم."
                            ),
                            "chosen": fp,
                            "rejected": dp,
                        }
                        dpo_fh.write(json.dumps(dpo_record, ensure_ascii=False) + "\n")
                        dpo_count += 1

    return {
        "sft_path": sft_path,
        "dpo_path": dpo_path,
        "sft_count": sft_count,
        "dpo_count": dpo_count,
    }
