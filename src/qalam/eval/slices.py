"""Stratified dev and frozen held-out benchmark slices for `QalamEval`."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from qalam.pipeline.align import align_jp_for_en_range
from qalam.pipeline.engine import split_paragraphs

if TYPE_CHECKING:
    from qalam.pipeline.engine import TranslationPipeline

_OOD_NOIR_EN = """The rain hammered against the warehouse roof like a hundred impatient fingers.

Inspector Nadia tightened her coat collar and stepped past the rusted chain.

Captain Tariq stood beside the dark ledger table, his lantern casting long, crooked shadows across the crates.

“Nadia, wait!” Tariq called sharply as she reached for the iron lock. “You don't know who owns that manifest.”

She took a deep breath, steadied her shaking fingers, and turned to face him.

“I promised the dockworker's widow I would finish this tonight,” Nadia replied. “There is no turning back now.”

Tariq sighed, rubbing his scarred jaw. He couldn't help himself; he had always respected stubborn people, even when they walked straight into trouble.

“It was supposed to be a routine inspection,” he muttered, lowering his voice. “Three barrels of olive oil, nothing more.”

“Then why is your hand trembling?” Nadia asked, raising the lantern between them.

Silence fell over the room, broken only by the distant horn of a cargo ship cutting through the fog.

At last, Tariq reached inside his jacket and laid a brass key on the damp wood.

“Take it,” he whispered. “And whatever you find down there, don't breathe a word until morning.”"""


@dataclass(frozen=True)
class EvalSlice:
    id: str
    split: Literal["dev", "heldout"]
    category: str
    description: str
    chapter_id: str | None = None
    start_para: int = 1
    end_para: int = 20
    inline_en: str = ""
    diagnostic_questions: list[str] = field(default_factory=list)


DEV_SLICES: tuple[EvalSlice, ...] = (
    EvalSlice(
        id="dev_01_opening_gender",
        split="dev",
        category="gender_and_multi_voice",
        description="Arc 7 Ch 1 opening: Ram helplessness, Emilia, female Patrasche, Anastasia dialect, Volcanica.",
        chapter_id="arc7-ch01",
        start_para=1,
        end_para=22,
        diagnostic_questions=[
            "Is Patrasche consistently treated as feminine in Arabic nouns/adjectives/verbs (no masculine clash like 'تنين... الرابضة')?",
            "Does Emilia's dialogue feel breathless and caring without breaking Re:Zero worldbuilding (e.g., no misplaced religious formulas like 'الحمد لله')?",
            "Is Anastasia's lively voice preserved naturally without jarring regional slang OR stiff bureaucratic MSA?",
            "Is the opening free of English calques (e.g., no 'شعرت بإحساس', 'كان يُفترض أن', 'حرفياً')?",
        ],
    ),
    EvalSlice(
        id="dev_02_beatrice_voice",
        split="dev",
        category="character_voice_tics",
        description="Arc 7 Ch 2 opening: Beatrice's signature cadence (~かしら / I suppose) and Subaru banter.",
        chapter_id="arc7-ch02",
        start_para=1,
        end_para=20,
        diagnostic_questions=[
            "Is Beatrice's lofty yet affectionate voice ('I suppose' / 〜かしら) rendered naturally in Arabic without robotic repetition?",
            "Does Subaru sound lively, impulsive, and distinct from Beatrice's register?",
            "Are Arabic guillemets «...» and dialogue pacing crisp and natural?",
        ],
    ),
    EvalSlice(
        id="dev_03_action_climax",
        split="dev",
        category="visceral_action_fidelity",
        description="Arc 7 Ch 1 climax: Subaru dying, calling Rem's name, high emotional crescendo.",
        chapter_id="arc7-ch01",
        start_para=455,
        end_para=472,
        diagnostic_questions=[
            "Are action and pain verbs vivid, concise, and active (not passive/nominalized)?",
            "Is every sentence preserved accurately with zero omitted lines or mistranslated time expressions?",
            "Does the emotional climax build natural Arabic cadence without dubbed clichés like 'بحق السماء'?",
        ],
    ),
    EvalSlice(
        id="dev_04_psych_monologue",
        split="dev",
        category="aranjiyyah_syntax",
        description="Arc 7 Ch 3 mid-chapter: tactical internal monologue analyzing fight odds vs Rem.",
        chapter_id="arc7-ch03",
        start_para=125,
        end_para=142,
        diagnostic_questions=[
            "Is English past-perfect / hedging prose restructured cleanly into Arabic without 'كان قد' overuse or 'نوع من' hedges?",
            "Does Arabic syndetic cohesion (و، فـ، ثم، إذ، غير أن) flow smoothly across reasoning sentences?",
            "Are tactical details and logical negations preserved accurately?",
        ],
    ),
    EvalSlice(
        id="dev_05_out_of_domain",
        split="dev",
        category="cross_novel_generalization",
        description="Original non-Re:Zero noir mystery scene: female inspector Nadia & veteran captain Tariq.",
        inline_en=_OOD_NOIR_EN,
        diagnostic_questions=[
            "Is the vocative imperative 'Nadia, wait!' translated in feminine Arabic ('انتظري' not 'انتظر')?",
            "Are English idioms ('took a deep breath', 'no turning back', 'couldn't help himself', 'supposed to be') rendered in authentic literary Arabic?",
            "Are Nadia's sharp investigative tone and Tariq's weary veteran voice distinct?",
            "Is the storm atmosphere evocative and free of stiff literal calques?",
        ],
    ),
)

# Frozen held-out validation slices — DO NOT inspect or tune rules on these directly!
HELDOUT_SLICES: tuple[EvalSlice, ...] = (
    EvalSlice(
        id="heldout_01_rem_chase",
        split="heldout",
        category="heldout_action_dialogue",
        description="Frozen validation slice from Arc 7 Ch 5.",
        chapter_id="arc7-ch05",
        start_para=155,
        end_para=174,
        diagnostic_questions=[
            "Are character genders, voices, and dialogue exchanges accurate and distinct?",
            "Is the Arabic prose natural, idiomatic, and free of ‘Aranjiyyah?",
            "Is every source detail faithfully preserved with zero omissions?",
        ],
    ),
    EvalSlice(
        id="heldout_02_vollachia_camp",
        split="heldout",
        category="heldout_world_exposition",
        description="Frozen validation slice from Arc 7 Ch 6.",
        chapter_id="arc7-ch06",
        start_para=165,
        end_para=184,
        diagnostic_questions=[
            "Are worldbuilding terms and descriptions rendered with literary Arabic clarity?",
            "Is the prose free of English syntax calques and passive bloat?",
            "Is every source fact and nuance preserved accurately?",
        ],
    ),
)


def get_slices(suite: Literal["dev", "heldout"] = "dev", only_ids: list[str] | None = None) -> tuple[EvalSlice, ...]:
    """Return slices for `dev` or `heldout`, optionally filtered by slice IDs."""
    pool = DEV_SLICES if suite == "dev" else HELDOUT_SLICES
    if not only_ids:
        return pool
    wanted = set(only_ids)
    return tuple(s for s in pool if s.id in wanted)


def load_slice_sources(
    pipeline: TranslationPipeline,
    eval_slice: EvalSlice,
) -> tuple[str, str, list[str]]:
    """Load `(en_text, jp_text, en_paragraphs)` for an `EvalSlice`."""
    if eval_slice.inline_en:
        en_paras = split_paragraphs(eval_slice.inline_en)
        return eval_slice.inline_en.strip(), "", en_paras

    if not eval_slice.chapter_id:
        raise ValueError(f"EvalSlice {eval_slice.id!r} has neither inline_en nor chapter_id.")
    source_en, source_jp = pipeline._load_sources(eval_slice.chapter_id)
    en_all = split_paragraphs(source_en)
    s_idx = max(0, eval_slice.start_para - 1)
    e_idx = min(len(en_all), eval_slice.end_para)
    en_paras = en_all[s_idx:e_idx]
    jp_all = split_paragraphs(source_jp) if source_jp.strip() else []
    jp_paras = align_jp_for_en_range(en_all, jp_all, s_idx, e_idx) if jp_all else []
    return "\n\n".join(en_paras), "\n\n".join(jp_paras), en_paras
