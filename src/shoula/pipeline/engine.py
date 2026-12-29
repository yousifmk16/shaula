"""Core orchestration engine for the 3-pass hybrid translation pipeline."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml

from shoula.llm.base import LLMProvider, extract_json_object
from shoula.llm.cache import DiskLLMCache
from shoula.llm.factory import create_provider
from shoula.models import (
    ChapterAnalysis,
    ChapterMemory,
    CharacterProfile,
    CharacterStore,
    ChunkPlan,
    GlossaryEntry,
    GlossaryStore,
    MemoryStore,
    ProjectConfig,
    QAEditSummary,
    QAReport,
    StageModelConfig,
    ToneName,
)
from shoula.pipeline.align import align_jp_for_en_range
from shoula.pipeline.context_filter import filter_context_for_chunk
from shoula.pipeline.dedup import deduplicate_boundary
from shoula.pipeline.prompts import (
    build_analyzer_messages,
    build_critic_polish_messages,
    build_editor_messages,
    build_writer_messages,
)
from shoula.pipeline.usage import append_usage_record
from shoula.style.linter import check_glossary_adherence, lint_arabic_text
from shoula.style.typography import normalize_arabic_typography

DEFAULT_PROJECTS_DIR = Path("projects")
StageName = Literal["analyze", "draft", "qa"]


def split_paragraphs(text: str) -> list[str]:
    """Split text into clean non-empty paragraphs."""
    return [p.strip() for p in text.replace("\r\n", "\n").split("\n\n") if p.strip()]


def _estimate_para_units(para: str) -> int:
    """Estimate word-equivalent length (EN words or JP chars / 3)."""
    words = len(para.split())
    if words >= 4:
        return words
    return max(1, len(para.strip()) // 3)


def build_fallback_chunks(paragraphs: list[str], word_target: int = 1500) -> list[ChunkPlan]:
    """Partition paragraphs into chunks targeting ~word_target words each."""
    if not paragraphs:
        return []
    chunks: list[ChunkPlan] = []
    start = 1
    units = 0
    for idx, para in enumerate(paragraphs, start=1):
        wc = _estimate_para_units(para)
        if units > 0 and units + wc > word_target:
            chunks.append(
                ChunkPlan(
                    chunk_index=len(chunks) + 1,
                    start_paragraph=start,
                    end_paragraph=idx - 1,
                )
            )
            start = idx
            units = wc
        else:
            units += wc
    chunks.append(
        ChunkPlan(
            chunk_index=len(chunks) + 1,
            start_paragraph=start,
            end_paragraph=len(paragraphs),
        )
    )
    return chunks


def enforce_chunk_word_limit(
    chunks: list[ChunkPlan],
    primary_paras: list[str],
    max_words: int = 1500,
) -> list[ChunkPlan]:
    """Sub-split any oversized chunk (> 1.35x max_words) into balanced paragraph ranges."""
    if not primary_paras:
        return chunks
    threshold = int(max_words * 1.35)
    refined: list[ChunkPlan] = []
    for chunk in chunks:
        s_idx = max(0, chunk.start_paragraph - 1)
        e_idx = min(len(primary_paras), chunk.end_paragraph)
        sub_paras = primary_paras[s_idx:e_idx]
        if not sub_paras:
            continue
        total_units = sum(_estimate_para_units(p) for p in sub_paras)
        if total_units <= threshold or len(sub_paras) == 1:
            refined.append(
                ChunkPlan(
                    chunk_index=len(refined) + 1,
                    start_paragraph=s_idx + 1,
                    end_paragraph=e_idx,
                    focus=chunk.focus,
                )
            )
        else:
            sub_chunks = build_fallback_chunks(sub_paras, word_target=max_words)
            for sc in sub_chunks:
                refined.append(
                    ChunkPlan(
                        chunk_index=len(refined) + 1,
                        start_paragraph=s_idx + sc.start_paragraph,
                        end_paragraph=s_idx + sc.end_paragraph,
                        focus=chunk.focus,
                    )
                )
    return refined


def _build_voice_diagnostics(
    ar_text: str,
    source_en: str,
    source_jp: str,
    characters: CharacterStore,
) -> list[str]:
    """Collect voice, gender-agreement, guillemet, and stylometric diagnostics for Pass 3 QA."""
    from shoula.style.benchmark import evaluate_chapter_stylometrics
    from shoula.style.voice_audit import audit_voice_consistency

    diags: list[str] = []
    voice = audit_voice_consistency(
        ar_text, source_en=source_en, source_jp=source_jp, characters=characters
    )
    for gm in voice.gender_mismatches[:5]:
        diags.append(
            f"تعارض تذكير/تأنيث محتمل (سطر {gm['line']}): «{gm['verb']} {gm['character']}» "
            f"(الجنس المعتمد: {gm['expected_gender']})"
        )
    if voice.unbalanced_quotes:
        diags.append(f"أقواس تنصيص عربية غير متوازنة «» في {len(voice.unbalanced_quotes)} فقرة.")
    for vm in voice.voice_marker_checks:
        if vm["status"] == "missing":
            diags.append(f"لازمة نطق الشخصية مفقودة: {vm['character']} ({vm.get('jp_cue', '')})")

    stylo = evaluate_chapter_stylometrics(ar_text)
    if stylo["ar_words"] >= 200 and stylo["syndetic_cohesion"] < 0.40:
        diags.append(
            f"تماسك الربط العربي منخفض ({stylo['syndetic_cohesion']:.2f})؛ "
            "نوّع بأدوات الربط الأصيلة (و، فـ، ثم، إذ، غير أن)."
        )
    if stylo["ar_words"] >= 200 and stylo["mattr_100"] < 0.78:
        diags.append(
            f"ثراء المعجم متوسط/منخفض (MATTR={stylo['mattr_100']:.3f})؛ "
            "تجنّب التكرار اللفظي الرتيب."
        )
    return diags


class TranslationPipeline:
    """Manages a novel project and executes the hybrid 3-pass translation workflow."""

    def __init__(
        self,
        slug: str,
        *,
        projects_dir: Path | None = None,
        transport: httpx.BaseTransport | None = None,
        cache_dir: Path | None = None,
        use_cache: bool = True,
    ) -> None:
        self.slug = slug
        self.projects_dir = Path(projects_dir) if projects_dir else DEFAULT_PROJECTS_DIR
        self.project_dir = self.projects_dir / slug
        self.config_path = self.project_dir / "project.yaml"
        self.glossary_path = self.project_dir / "glossary.yaml"
        self.characters_path = self.project_dir / "characters.yaml"
        self.memory_path = self.project_dir / "memory" / "summaries.json"
        self.usage_log_path = self.project_dir / "usage_log.jsonl"
        self.chapters_dir = self.project_dir / "chapters"
        self._transport = transport
        self.use_cache = use_cache
        self.cache = DiskLLMCache(cache_dir=cache_dir)

    def exists(self) -> bool:
        return self.config_path.exists()

    def load_config(self) -> ProjectConfig:
        if not self.config_path.exists():
            raise FileNotFoundError(f"Project {self.slug!r} not found at {self.config_path}")
        with self.config_path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        return ProjectConfig.model_validate(data)

    def save_config(self, config: ProjectConfig) -> None:
        self.project_dir.mkdir(parents=True, exist_ok=True)
        with self.config_path.open("w", encoding="utf-8") as fh:
            yaml.safe_dump(
                config.model_dump(mode="json"),
                fh,
                allow_unicode=True,
                sort_keys=False,
            )

    def load_glossary(self) -> GlossaryStore:
        if not self.glossary_path.exists():
            return GlossaryStore()
        with self.glossary_path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        return GlossaryStore.model_validate(data)

    def save_glossary(self, store: GlossaryStore) -> None:
        self.project_dir.mkdir(parents=True, exist_ok=True)
        with self.glossary_path.open("w", encoding="utf-8") as fh:
            yaml.safe_dump(
                store.model_dump(mode="json"),
                fh,
                allow_unicode=True,
                sort_keys=False,
            )

    def load_characters(self) -> CharacterStore:
        if not self.characters_path.exists():
            return CharacterStore()
        with self.characters_path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        return CharacterStore.model_validate(data)

    def save_characters(self, store: CharacterStore) -> None:
        self.project_dir.mkdir(parents=True, exist_ok=True)
        with self.characters_path.open("w", encoding="utf-8") as fh:
            yaml.safe_dump(
                store.model_dump(mode="json"),
                fh,
                allow_unicode=True,
                sort_keys=False,
            )

    def load_memory(self) -> MemoryStore:
        if not self.memory_path.exists():
            return MemoryStore()
        with self.memory_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return MemoryStore.model_validate(data)

    def save_memory(self, store: MemoryStore) -> None:
        self.memory_path.parent.mkdir(parents=True, exist_ok=True)
        with self.memory_path.open("w", encoding="utf-8") as fh:
            json.dump(store.model_dump(mode="json"), fh, ensure_ascii=False, indent=2)

    def chapter_dir(self, chapter_id: str) -> Path:
        return self.chapters_dir / chapter_id

    def list_chapters(self) -> list[str]:
        if not self.chapters_dir.exists():
            return []
        return sorted(p.name for p in self.chapters_dir.iterdir() if p.is_dir())

    def _resolve_provider(
        self,
        stage_cfg: StageModelConfig,
        provider_override: str | None = None,
        stage_spec: str | None = None,
    ) -> tuple[LLMProvider, StageModelConfig]:
        cfg = stage_cfg.model_copy()
        if stage_spec:
            if ":" in stage_spec:
                prov, mod = stage_spec.split(":", 1)
                cfg.provider = prov.strip().lower()  # type: ignore[assignment]
                cfg.model = mod.strip()
            else:
                cfg.provider = stage_spec.strip().lower()  # type: ignore[assignment]
        elif provider_override:
            cfg.provider = provider_override.strip().lower()  # type: ignore[assignment]
            if cfg.provider == "mock":
                cfg.model = "mock-v1"
        provider = create_provider(
            cfg.provider,
            cfg.model,
            base_url=cfg.base_url,
            transport=self._transport,
        )
        return provider, cfg

    def _invoke_provider(
        self,
        provider: LLMProvider,
        messages,
        *,
        chapter_id: str,
        stage: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool = False,
    ):
        """Invoke an LLM provider with optional disk caching and usage logging."""
        key = self.cache.make_key(
            provider.provider_name, provider.model, temperature, json_mode, list(messages)
        )
        if self.use_cache and provider.provider_name != "mock":
            cached_resp = self.cache.get(key)
            if cached_resp is not None:
                append_usage_record(
                    self.usage_log_path,
                    chapter_id=chapter_id,
                    stage=stage,
                    provider=provider.provider_name,
                    model=provider.model,
                    input_tokens=cached_resp.input_tokens,
                    output_tokens=cached_resp.output_tokens,
                    cached=True,
                    duration_ms=0,
                    cost_usd=0.0,
                )
                return cached_resp

        t0 = time.monotonic()
        resp = provider.complete(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=json_mode,
        )
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        if self.use_cache and provider.provider_name != "mock":
            self.cache.put(key, resp)
        cost_usd = resp.raw.get("total_cost_usd") if isinstance(resp.raw, dict) else None
        append_usage_record(
            self.usage_log_path,
            chapter_id=chapter_id,
            stage=stage,
            provider=provider.provider_name,
            model=provider.model,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            cached=False,
            duration_ms=elapsed_ms,
            cost_usd=float(cost_usd) if isinstance(cost_usd, (int, float)) else None,
        )
        return resp

    def _call_json(
        self,
        provider: LLMProvider,
        messages,
        *,
        chapter_id: str,
        stage: str,
        temperature: float,
        max_tokens: int,
    ) -> dict:
        resp = self._invoke_provider(
            provider,
            messages,
            chapter_id=chapter_id,
            stage=stage,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=True,
        )
        try:
            return extract_json_object(resp.content)
        except ValueError:
            # One retry requesting strict JSON only
            retry_messages = list(messages) + [
                messages[0].model_copy(
                    update={
                        "role": "user",
                        "content": "Return ONLY a valid JSON object matching the requested schema, with no extra text.",
                    }
                )
            ]
            resp2 = self._invoke_provider(
                provider,
                retry_messages,
                chapter_id=chapter_id,
                stage=f"{stage}-retry",
                temperature=0.0,
                max_tokens=max_tokens,
                json_mode=True,
            )
            return extract_json_object(resp2.content)

    def _merge_proposals(
        self,
        analysis: ChapterAnalysis,
        *,
        auto_approve: bool = False,
    ) -> tuple[int, int]:
        glossary = self.load_glossary()
        characters = self.load_characters()
        existing_terms = {e.en.strip().lower() for e in glossary.entries}
        existing_chars = {c.name_en.strip().lower() for c in characters.characters}

        added_terms = 0
        for term in analysis.new_terms:
            key = term.en.strip().lower()
            if key and key not in existing_terms:
                glossary.entries.append(
                    GlossaryEntry(
                        en=term.en,
                        jp=term.jp,
                        ar=term.ar,
                        category=term.category,
                        notes=term.notes,
                        status="approved" if auto_approve else "pending",
                    )
                )
                existing_terms.add(key)
                added_terms += 1

        added_chars = 0
        for char in analysis.new_characters:
            key = char.name_en.strip().lower()
            if key and key not in existing_chars:
                characters.characters.append(
                    CharacterProfile(
                        name_en=char.name_en,
                        name_jp=char.name_jp,
                        name_ar=char.name_ar,
                        gender=char.gender,
                        role=char.role,
                        voice_notes=char.voice_notes,
                        status="approved" if auto_approve else "pending",
                    )
                )
                existing_chars.add(key)
                added_chars += 1

        if added_terms:
            self.save_glossary(glossary)
        if added_chars:
            self.save_characters(characters)
        return added_terms, added_chars

    def _load_sources(self, chapter_id: str) -> tuple[str, str]:
        """Load available source texts (EN-only, JP-only, or dual EN+JP)."""
        cdir = self.chapter_dir(chapter_id)
        en_path = cdir / "source_en.txt"
        jp_path = cdir / "source_jp.txt"
        source_en = en_path.read_text(encoding="utf-8") if en_path.exists() else ""
        source_jp = jp_path.read_text(encoding="utf-8") if jp_path.exists() else ""
        if not source_en.strip() and not source_jp.strip():
            raise FileNotFoundError(
                f"No source_en.txt or source_jp.txt found for chapter {chapter_id!r} in {cdir}"
            )
        return source_en, source_jp

    def analyze_chapter(
        self,
        chapter_id: str,
        *,
        provider_override: str | None = None,
        analyzer_spec: str | None = None,
        auto_approve_glossary: bool = False,
    ) -> tuple[ChapterAnalysis, int, int]:
        """Run Pass 1 (Orchestrator / Analyzer) and persist analysis.json."""
        config = self.load_config()
        cdir = self.chapter_dir(chapter_id)
        source_en, source_jp = self._load_sources(chapter_id)

        glossary = self.load_glossary()
        characters = self.load_characters()
        memory = self.load_memory()

        provider, cfg = self._resolve_provider(
            config.stages.analyzer,
            provider_override=provider_override,
            stage_spec=analyzer_spec,
        )
        messages = build_analyzer_messages(
            config, chapter_id, source_en, source_jp, glossary, characters, memory
        )
        raw_json = self._call_json(
            provider,
            messages,
            chapter_id=chapter_id,
            stage="analyze",
            temperature=cfg.temperature,
            max_tokens=cfg.max_tokens,
        )
        raw_json.setdefault("chapter_id", chapter_id)
        analysis = ChapterAnalysis.model_validate(raw_json)

        # Ensure chunks cover all paragraphs and respect max chunk word budget
        primary_paras = split_paragraphs(source_en if source_en.strip() else source_jp)
        if not analysis.chunks or analysis.chunks[-1].end_paragraph < len(primary_paras):
            analysis.chunks = build_fallback_chunks(primary_paras, config.chunk_word_target)
        else:
            analysis.chunks = enforce_chunk_word_limit(
                analysis.chunks, primary_paras, config.chunk_word_target
            )

        (cdir / "analysis.json").write_text(
            json.dumps(analysis.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        added_terms, added_chars = self._merge_proposals(
            analysis, auto_approve=auto_approve_glossary
        )
        return analysis, added_terms, added_chars

    def draft_chapter(
        self,
        chapter_id: str,
        *,
        provider_override: str | None = None,
        writer_spec: str | None = None,
        tone_override: ToneName | None = None,
    ) -> str:
        """Run Pass 2 (Literary Arabic Writer) chunk by chunk and persist draft.md."""
        config = self.load_config()
        if tone_override:
            config.tone = tone_override
        cdir = self.chapter_dir(chapter_id)
        source_en, source_jp = self._load_sources(chapter_id)
        analysis = ChapterAnalysis.model_validate(
            json.loads((cdir / "analysis.json").read_text(encoding="utf-8"))
        )

        glossary = self.load_glossary()
        characters = self.load_characters()
        en_paras = split_paragraphs(source_en) if source_en.strip() else []
        jp_paras = split_paragraphs(source_jp) if source_jp.strip() else []
        primary_paras = en_paras if en_paras else jp_paras

        raw_chunks = analysis.chunks or build_fallback_chunks(primary_paras, config.chunk_word_target)
        chunks = enforce_chunk_word_limit(raw_chunks, primary_paras, config.chunk_word_target)
        provider, cfg = self._resolve_provider(
            config.stages.writer,
            provider_override=provider_override,
            stage_spec=writer_spec,
        )

        chunk_dir = cdir / "chunks"
        chunk_dir.mkdir(parents=True, exist_ok=True)
        # Save the effective chunk plan so chunked Pass 3 QA aligns 1-to-1
        (chunk_dir / "plan.json").write_text(
            json.dumps([c.model_dump(mode="json") for c in chunks], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        draft_parts: list[str] = []
        previous_tail_ar = ""
        for chunk in chunks:
            ckpt = chunk_dir / f"draft_{chunk.chunk_index:02d}.md"
            if ckpt.exists():
                cached_piece = ckpt.read_text(encoding="utf-8").strip()
                if cached_piece:
                    draft_parts.append(cached_piece)
                    previous_tail_ar = "\n\n".join(split_paragraphs(cached_piece)[-3:])
                    continue

            s_idx = max(0, chunk.start_paragraph - 1)
            e_idx = min(len(primary_paras), chunk.end_paragraph)
            if en_paras:
                chunk_en = "\n\n".join(en_paras[s_idx:e_idx])
                chunk_jp = ""
                if jp_paras:
                    aligned_jp = align_jp_for_en_range(en_paras, jp_paras, s_idx, e_idx)
                    chunk_jp = "\n\n".join(aligned_jp)
            else:
                chunk_en = ""
                chunk_jp = "\n\n".join(jp_paras[s_idx:e_idx])

            if not chunk_en.strip() and not chunk_jp.strip():
                continue

            relevant_scenes = [
                sc
                for sc in analysis.scenes
                if not (
                    sc.end_paragraph < chunk.start_paragraph
                    or sc.start_paragraph > chunk.end_paragraph
                )
            ]
            chunk_glossary, chunk_characters = filter_context_for_chunk(
                chunk_en, chunk_jp, relevant_scenes, glossary, characters
            )
            messages = build_writer_messages(
                config,
                analysis,
                chunk_en,
                chunk_jp,
                chunk_glossary,
                chunk_characters,
                relevant_scenes,
                previous_tail_ar,
            )
            resp = self._invoke_provider(
                provider,
                messages,
                chapter_id=chapter_id,
                stage="draft",
                temperature=cfg.temperature,
                max_tokens=cfg.max_tokens,
            )
            piece = resp.content.strip()
            piece_paras = split_paragraphs(piece)
            if draft_parts:
                prev_paras = split_paragraphs(draft_parts[-1])
                deduped_paras, _removed = deduplicate_boundary(prev_paras, piece_paras)
                piece = "\n\n".join(deduped_paras).strip()
            ckpt.write_text(piece + "\n", encoding="utf-8")
            draft_parts.append(piece)
            tail_paras = split_paragraphs(piece)
            previous_tail_ar = "\n\n".join(tail_paras[-3:])

        draft_text = "\n\n".join(draft_parts).strip() + "\n"
        (cdir / "draft.md").write_text(draft_text, encoding="utf-8")
        return draft_text

    def qa_chapter(
        self,
        chapter_id: str,
        *,
        provider_override: str | None = None,
        editor_spec: str | None = None,
        tone_override: ToneName | None = None,
    ) -> tuple[str, QAReport]:
        """Run Pass 3 (Anti-‘Aranjiyyah Linter + QA Editor) and persist final.md & qa_report.json."""
        config = self.load_config()
        if tone_override:
            config.tone = tone_override
        cdir = self.chapter_dir(chapter_id)
        source_en, source_jp = self._load_sources(chapter_id)
        analysis = ChapterAnalysis.model_validate(
            json.loads((cdir / "analysis.json").read_text(encoding="utf-8"))
        )
        draft_text = (cdir / "draft.md").read_text(encoding="utf-8")

        glossary = self.load_glossary()
        characters = self.load_characters()

        # Deterministic lint & voice diagnostics BEFORE QA pass
        lint_before = lint_arabic_text(draft_text)
        lint_before.glossary_warnings = check_glossary_adherence(
            draft_text, source_en, source_jp, glossary, characters
        )
        voice_diags = _build_voice_diagnostics(draft_text, source_en, source_jp, characters)
        primary_source = source_en if source_en.strip() else source_jp
        en_paras = split_paragraphs(source_en) if source_en.strip() else []
        jp_paras = split_paragraphs(source_jp) if source_jp.strip() else []
        src_count = len(split_paragraphs(primary_source))
        ar_count = len(split_paragraphs(draft_text))
        lint_before.paragraph_parity_note = f"فقرات الأصل: {src_count} | فقرات المسودة: {ar_count}"

        provider, cfg = self._resolve_provider(
            config.stages.editor,
            provider_override=provider_override,
            stage_spec=editor_spec,
        )

        # Use chunked Pass 3 with per-chunk checkpoints for multi-chunk long chapters
        chunk_dir = cdir / "chunks"
        plan_path = chunk_dir / "plan.json"
        chunk_drafts = sorted(chunk_dir.glob("draft_*.md")) if chunk_dir.exists() else []
        use_chunked_qa = (
            len(chunk_drafts) > 1
            and plan_path.exists()
            and lint_before.total_words > 1200
        )

        edits: list[QAEditSummary] = []
        mqm_accum: dict[str, list[int]] = {}
        review_queue: list[str] = []
        fidelity_notes_parts: list[str] = []
        approved = True

        if use_chunked_qa:
            plans = [
                ChunkPlan.model_validate(item)
                for item in json.loads(plan_path.read_text(encoding="utf-8"))
            ]
            revised_parts: list[str] = []
            for plan in plans:
                draft_ckpt = chunk_dir / f"draft_{plan.chunk_index:02d}.md"
                if not draft_ckpt.exists():
                    continue
                qa_ckpt = chunk_dir / f"qa_{plan.chunk_index:02d}.json"
                if qa_ckpt.exists():
                    raw_chunk_json = json.loads(qa_ckpt.read_text(encoding="utf-8"))
                else:
                    c_draft = draft_ckpt.read_text(encoding="utf-8").strip()
                    s_idx = max(0, plan.start_paragraph - 1)
                    e_idx = plan.end_paragraph
                    if en_paras:
                        c_en = "\n\n".join(en_paras[s_idx:min(len(en_paras), e_idx)])
                        c_jp = (
                            "\n\n".join(align_jp_for_en_range(en_paras, jp_paras, s_idx, min(len(en_paras), e_idx)))
                            if jp_paras
                            else ""
                        )
                    else:
                        c_en = ""
                        c_jp = "\n\n".join(jp_paras[s_idx:min(len(jp_paras), e_idx)])
                    relevant_scenes = [
                        sc
                        for sc in analysis.scenes
                        if not (
                            sc.end_paragraph < plan.start_paragraph
                            or sc.start_paragraph > plan.end_paragraph
                        )
                    ]
                    c_glossary, c_chars = filter_context_for_chunk(
                        c_en, c_jp, relevant_scenes, glossary, characters
                    )
                    c_lint = lint_arabic_text(c_draft)
                    c_lint.glossary_warnings = check_glossary_adherence(
                        c_draft, c_en, c_jp, c_glossary, c_chars
                    )
                    c_diags = _build_voice_diagnostics(c_draft, c_en, c_jp, c_chars)
                    c_msgs = build_editor_messages(
                        config,
                        analysis,
                        c_en,
                        c_jp,
                        c_draft,
                        c_glossary,
                        c_chars,
                        c_lint,
                        voice_diagnostics=c_diags,
                    )
                    raw_chunk_json = self._call_json(
                        provider,
                        c_msgs,
                        chapter_id=chapter_id,
                        stage="qa",
                        temperature=cfg.temperature,
                        max_tokens=cfg.max_tokens,
                    )
                    qa_ckpt.write_text(
                        json.dumps(raw_chunk_json, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )

                c_draft_fallback = draft_ckpt.read_text(encoding="utf-8").strip()
                c_revised = str(raw_chunk_json.get("revised_text") or c_draft_fallback).strip()
                if revised_parts:
                    prev_p = split_paragraphs(revised_parts[-1])
                    next_p = split_paragraphs(c_revised)
                    cleaned_p, _rem = deduplicate_boundary(prev_p, next_p)
                    c_revised = "\n\n".join(cleaned_p).strip()
                revised_parts.append(c_revised)
                for item in raw_chunk_json.get("edits_made") or []:
                    if isinstance(item, dict):
                        edits.append(QAEditSummary.model_validate(item))
                for k, v in (raw_chunk_json.get("mqm_scores") or {}).items():
                    if isinstance(v, (int, float)):
                        mqm_accum.setdefault(str(k), []).append(int(v))
                for q in raw_chunk_json.get("review_queue") or []:
                    if q:
                        review_queue.append(f"[Chunk {plan.chunk_index}] {q}")
                fn = str(raw_chunk_json.get("fidelity_notes") or "").strip()
                if fn:
                    fidelity_notes_parts.append(f"[Chunk {plan.chunk_index}] {fn}")
                approved = approved and bool(raw_chunk_json.get("approved", True))

            final_text = "\n\n".join(revised_parts).strip() + "\n"
            mqm_scores = {k: round(sum(vs) / len(vs)) for k, vs in mqm_accum.items()}
            fidelity_notes = "\n".join(fidelity_notes_parts)
        else:
            messages = build_editor_messages(
                config,
                analysis,
                source_en,
                source_jp,
                draft_text,
                glossary,
                characters,
                lint_before,
                voice_diagnostics=voice_diags,
            )
            raw_json = self._call_json(
                provider,
                messages,
                chapter_id=chapter_id,
                stage="qa",
                temperature=cfg.temperature,
                max_tokens=cfg.max_tokens,
            )
            final_text = str(raw_json.get("revised_text") or draft_text).strip() + "\n"
            edits = [
                QAEditSummary.model_validate(item)
                for item in (raw_json.get("edits_made") or [])
                if isinstance(item, dict)
            ]
            mqm_scores = {
                str(k): int(v)
                for k, v in (raw_json.get("mqm_scores") or {}).items()
                if isinstance(v, (int, float))
            }
            review_queue = [str(item) for item in (raw_json.get("review_queue") or []) if item]
            fidelity_notes = str(raw_json.get("fidelity_notes", ""))
            approved = bool(raw_json.get("approved", True))

        final_text, _typo_fixes = normalize_arabic_typography(final_text)

        # Deterministic lint AFTER QA pass
        lint_after = lint_arabic_text(final_text)
        lint_after.glossary_warnings = check_glossary_adherence(
            final_text, source_en, source_jp, glossary, characters
        )
        ar_after_count = len(split_paragraphs(final_text))
        lint_after.paragraph_parity_note = (
            f"فقرات الأصل: {src_count} | فقرات النهائي: {ar_after_count}"
        )

        report = QAReport(
            chapter_id=chapter_id,
            lint_before=lint_before,
            lint_after=lint_after,
            mqm_scores=mqm_scores,
            edits_made=edits,
            review_queue=review_queue,
            fidelity_notes=fidelity_notes,
            approved=approved,
        )

        (cdir / "final.md").write_text(final_text, encoding="utf-8")
        (cdir / "qa_report.json").write_text(
            json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self._update_memory(chapter_id, analysis)
        return final_text, report

    def _update_memory(self, chapter_id: str, analysis: ChapterAnalysis) -> None:
        memory = self.load_memory()
        entry = ChapterMemory(
            chapter_id=chapter_id,
            title=analysis.chapter_title_ar,
            summary=analysis.summary,
            key_events=analysis.key_events,
            ending_state=analysis.continuity_notes,
        )
        for idx, existing in enumerate(memory.chapters):
            if existing.chapter_id == chapter_id:
                memory.chapters[idx] = entry
                self.save_memory(memory)
                return
        memory.chapters.append(entry)
        self.save_memory(memory)

    def critic_polish_chapter(
        self,
        chapter_id: str,
        *,
        target_score: int = 88,
        critic_spec: str = "agy-cli:gemini-4-neon-high",
        editor_spec: str | None = None,
        provider_override: str | None = None,
    ) -> dict[str, Any]:
        """Pass 4: Blind literary critic evaluation + surgical polish when below target_score."""
        from shoula.style.benchmark import judge_chapter_literary_quality

        config = self.load_config()
        cdir = self.chapter_dir(chapter_id)
        final_path = cdir / "final.md"
        if not final_path.exists():
            raise FileNotFoundError(f"No final.md found for {chapter_id!r}")

        original = final_path.read_text(encoding="utf-8")
        critic_before = judge_chapter_literary_quality(
            self,
            chapter_id,
            judge_spec=critic_spec,
            provider_override=provider_override,
        )
        score_before = int(critic_before.get("literary_score", 0))
        critiques = list(critic_before.get("critiques") or [])

        if score_before >= target_score or not critiques:
            report_data: dict[str, Any] = {
                "chapter_id": chapter_id,
                "polished": False,
                "target_score": target_score,
                "critic_before": critic_before,
                "applied_fixes": [],
                "lint_after_score": lint_arabic_text(original).score,
            }
            (cdir / "critic_report.json").write_text(
                json.dumps(report_data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            return report_data

        glossary = self.load_glossary()
        characters = self.load_characters()
        provider, cfg = self._resolve_provider(
            config.stages.editor,
            provider_override=provider_override,
            stage_spec=editor_spec,
        )
        messages = build_critic_polish_messages(
            config, chapter_id, original, critic_before, glossary, characters
        )
        raw_json = self._call_json(
            provider,
            messages,
            chapter_id=chapter_id,
            stage="polish",
            temperature=0.25,
            max_tokens=cfg.max_tokens,
        )
        candidate = str(raw_json.get("revised_text") or "").strip()
        # Safety guard against truncated or empty polish outputs
        if candidate and len(candidate) >= 0.75 * len(original.strip()):
            polished_text, _fixes = normalize_arabic_typography(candidate + "\n")
            final_path.write_text(polished_text, encoding="utf-8")
            applied = True
        else:
            polished_text = original
            applied = False

        report_data = {
            "chapter_id": chapter_id,
            "polished": applied,
            "target_score": target_score,
            "critic_before": critic_before,
            "applied_fixes": list(raw_json.get("applied_fixes") or []),
            "lint_after_score": lint_arabic_text(polished_text).score,
        }
        (cdir / "critic_report.json").write_text(
            json.dumps(report_data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return report_data

    def translate_chapter(
        self,
        chapter_id: str,
        *,
        from_stage: StageName = "analyze",
        auto_approve_glossary: bool = False,
        provider_override: str | None = None,
        analyzer_spec: str | None = None,
        writer_spec: str | None = None,
        editor_spec: str | None = None,
        tone_override: ToneName | None = None,
        critic_loop: bool = False,
        critic_target: int = 88,
        critic_spec: str = "agy-cli:gemini-4-neon-high",
        on_stage: Callable[[str], None] | None = None,
    ) -> tuple[str, QAReport]:
        """Run the full 3-pass (or 4-pass with critic_loop) hybrid pipeline."""
        order: list[StageName] = ["analyze", "draft", "qa"]
        start_idx = order.index(from_stage)

        if start_idx <= 0:
            if on_stage:
                on_stage("analyze")
            self.analyze_chapter(
                chapter_id,
                provider_override=provider_override,
                analyzer_spec=analyzer_spec,
                auto_approve_glossary=auto_approve_glossary,
            )

        if start_idx <= 1:
            if on_stage:
                on_stage("draft")
            self.draft_chapter(
                chapter_id,
                provider_override=provider_override,
                writer_spec=writer_spec,
                tone_override=tone_override,
            )

        if on_stage:
            on_stage("qa")
        final_text, report = self.qa_chapter(
            chapter_id,
            provider_override=provider_override,
            editor_spec=editor_spec,
            tone_override=tone_override,
        )
        if critic_loop:
            if on_stage:
                on_stage("polish")
            self.critic_polish_chapter(
                chapter_id,
                target_score=critic_target,
                critic_spec=critic_spec,
                editor_spec=editor_spec,
                provider_override=provider_override,
            )
            final_text = (self.chapter_dir(chapter_id) / "final.md").read_text(encoding="utf-8")
        return final_text, report
