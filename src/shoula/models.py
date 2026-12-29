"""Pydantic v2 data models for Shoula."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

ProviderName = Literal[
    "agy-cli",
    "gemini",
    "gemini-cli",
    "anthropic",
    "claude-cli",
    "openrouter",
    "openai",
    "ollama",
    "mock",
]

ToneName = Literal[
    "literary-authentic",
    "classical-elevated",
    "accessible-clean",
]

HonorificsPolicy = Literal[
    "localize",
    "keep",
    "omit",
]

ApprovalStatus = Literal["approved", "pending"]
GenderLabel = Literal["ذكر", "أنثى", "محايد", "غير معروف"]


class LLMMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class LLMResponse(BaseModel):
    content: str
    provider: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    raw: dict = Field(default_factory=dict)


class StageModelConfig(BaseModel):
    provider: ProviderName
    model: str
    base_url: str | None = None
    temperature: float = 0.2
    max_tokens: int = 8192


class StagesConfig(BaseModel):
    analyzer: StageModelConfig = Field(
        default_factory=lambda: StageModelConfig(
            provider="agy-cli",
            model="gemini-4-neon-high",
            temperature=0.1,
            max_tokens=8192,
        )
    )
    writer: StageModelConfig = Field(
        default_factory=lambda: StageModelConfig(
            provider="anthropic",
            model="claude-sonnet-4-20250514",
            temperature=0.45,
            max_tokens=8192,
        )
    )
    editor: StageModelConfig = Field(
        default_factory=lambda: StageModelConfig(
            provider="anthropic",
            model="claude-sonnet-4-20250514",
            temperature=0.2,
            max_tokens=8192,
        )
    )


class ProjectConfig(BaseModel):
    slug: str
    title: str
    title_ar: str = ""
    author: str = ""
    source_language: str = "en"
    reference_language: str | None = "jp"
    dual_source: bool = True
    tone: ToneName = "literary-authentic"
    honorifics_policy: HonorificsPolicy = "localize"
    custom_instructions: str = ""
    chunk_word_target: int = 1500
    stages: StagesConfig = Field(default_factory=StagesConfig)
    created_at: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )


class GlossaryEntry(BaseModel):
    en: str
    jp: str = ""
    ar: str
    aliases: list[str] = Field(default_factory=list)
    category: str = "general"
    notes: str = ""
    status: ApprovalStatus = "approved"


class GlossaryStore(BaseModel):
    entries: list[GlossaryEntry] = Field(default_factory=list)


class CharacterProfile(BaseModel):
    name_en: str
    name_jp: str = ""
    name_ar: str
    gender: GenderLabel = "غير معروف"
    role: str = ""
    relationships: str = ""
    voice_notes: str = ""
    honorifics_notes: str = ""
    address_map: dict[str, str] = Field(default_factory=dict)
    status: ApprovalStatus = "approved"


class CharacterStore(BaseModel):
    characters: list[CharacterProfile] = Field(default_factory=list)


class SceneBrief(BaseModel):
    scene_number: int
    start_paragraph: int
    end_paragraph: int
    setting: str = ""
    mood: str = ""
    active_characters: list[str] = Field(default_factory=list)
    gender_pronoun_notes: list[str] = Field(default_factory=list)
    honorific_guidance: list[str] = Field(default_factory=list)
    jp_en_nuance_notes: list[str] = Field(default_factory=list)
    metaphor_idiom_notes: list[str] = Field(default_factory=list)
    brief: str = ""


class ProposedTerm(BaseModel):
    en: str
    jp: str = ""
    ar: str
    category: str = "general"
    notes: str = ""


class ProposedCharacter(BaseModel):
    name_en: str
    name_jp: str = ""
    name_ar: str
    gender: GenderLabel = "غير معروف"
    role: str = ""
    voice_notes: str = ""


class ChunkPlan(BaseModel):
    chunk_index: int
    start_paragraph: int
    end_paragraph: int
    focus: str = ""


class ChapterAnalysis(BaseModel):
    chapter_id: str
    chapter_title_ar: str = ""
    summary: str = ""
    key_events: list[str] = Field(default_factory=list)
    scenes: list[SceneBrief] = Field(default_factory=list)
    new_terms: list[ProposedTerm] = Field(default_factory=list)
    new_characters: list[ProposedCharacter] = Field(default_factory=list)
    chunks: list[ChunkPlan] = Field(default_factory=list)
    continuity_notes: str = ""


class LintFinding(BaseModel):
    line: int
    column: int = 1
    rule_id: str
    category: str
    severity: Literal["high", "medium", "low"] = "medium"
    matched_text: str
    message: str
    suggestion: str
    penalty: int = 3


class LintReport(BaseModel):
    score: int = 100
    total_words: int = 0
    findings: list[LintFinding] = Field(default_factory=list)
    glossary_warnings: list[str] = Field(default_factory=list)
    paragraph_parity_note: str = ""
    category_counts: dict[str, int] = Field(default_factory=dict)


class QAEditSummary(BaseModel):
    category: str
    issue: str
    fix: str


class QAReport(BaseModel):
    chapter_id: str
    lint_before: LintReport
    lint_after: LintReport
    mqm_scores: dict[str, int] = Field(default_factory=dict)
    edits_made: list[QAEditSummary] = Field(default_factory=list)
    review_queue: list[str] = Field(default_factory=list)
    fidelity_notes: str = ""
    approved: bool = True


class ChapterMemory(BaseModel):
    chapter_id: str
    title: str = ""
    summary: str = ""
    key_events: list[str] = Field(default_factory=list)
    ending_state: str = ""


class MemoryStore(BaseModel):
    arc_recap: str = ""
    chapters: list[ChapterMemory] = Field(default_factory=list)
