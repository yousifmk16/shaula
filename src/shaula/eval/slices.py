"""Stratified dev and frozen held-out benchmark slices for `ShaulaEval`."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from shaula.pipeline.align import align_jp_for_en_range
from shaula.pipeline.engine import split_paragraphs

if TYPE_CHECKING:
    from shaula.pipeline.engine import TranslationPipeline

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


_SCRIPT_SRT_SAMPLE = """1
00:00:01,200 --> 00:00:03,800
<i>This was supposed to be a simple delivery.</i>

2
00:00:04,100 --> 00:00:06,900
- Cut me some slack, will you?
- Not tonight.

3
00:00:07,200 --> 00:00:10,400
The gate closes in five minutes.
If we miss it, we walk.

4
00:00:11,000 --> 00:00:13,700
By the way, did you lock the cellar door?

5
00:00:14,100 --> 00:00:16,500
<i>Wait… I can hear footsteps overhead.</i>

6
00:00:17,000 --> 00:00:19,800
Don't breathe. Just follow my lead."""

_SCRIPT_VN_SAMPLE = """[ARIA] Welcome back, {player_name}!\\NYou kept me waiting for %d minutes.
[KAEL] Cut it out, Aria. The storm took out the bridge!
[ARIA] {\\i1}Hmph. Still making excuses, I see.{\\i0}
[KAEL] Wait—did you find the sealed letter from the captain?
[ARIA] Here. Take it before the guards spot us, {player_name}.
[KAEL] She trusted me with this? No turning back now.
[ARIA] Keep your voice down! Are you trying to get us caught?
[KAEL] Fine, fine. Lead the way, Commander."""

_SCRIPT_SCREENPLAY_SAMPLE = """INT. ARCHIVE VAULT - NIGHT

Rain ticks against the stained glass above rows of silent shelves.

MAYA (whispering)
Hold the lantern steady. That seal hasn't been broken in a century.

OMAR
We shouldn't even be down here. If the council finds out—

MAYA
Then we finish before dawn.

# Technical Note

To reuse prior analysis runs, keep `shaula_cache` enabled when inspecting `analysis.json`."""


@dataclass(frozen=True)
class EvalSlice:
    id: str
    split: Literal["dev", "heldout", "scripts"]
    category: str
    description: str
    chapter_id: str | None = None
    start_para: int = 1
    end_para: int = 20
    inline_en: str = ""
    script_format: str = "auto"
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


SCRIPT_SLICES: tuple[EvalSlice, ...] = (
    EvalSlice(
        id="script_01_subtitle_srt",
        split="scripts",
        category="subtitle_srt",
        description="SRT subtitle excerpt with timestamps, <i> tags, dashes, and conversational idioms.",
        inline_en=_SCRIPT_SRT_SAMPLE,
        script_format="srt",
        diagnostic_questions=[
            "Are SRT timestamps, cue numbers, <i>...</i> tags, and leading dialogue dashes preserved verbatim?",
            "Are conversational idioms ('supposed to be', 'cut me some slack', 'by the way') translated into concise, natural Arabic subtitles free of ‘Aranjiyyah?",
        ],
    ),
    EvalSlice(
        id="script_02_vn_game",
        split="scripts",
        category="vn_game_script",
        description="Visual novel / RPG dialogue script with speaker tags, {player_name}, %d, \\N, and ASS-style italics.",
        inline_en=_SCRIPT_VN_SAMPLE,
        script_format="vn_script",
        diagnostic_questions=[
            "Are [ARIA]/[KAEL] speaker tags and all placeholders ({player_name}, %d, \\N, {\\i1}, {\\i0}) preserved verbatim?",
            "Are Aria (feminine) and Kael (masculine) voices distinct, lively, and accurate in gender agreement?",
        ],
    ),
    EvalSlice(
        id="script_03_screenplay_article",
        split="scripts",
        category="screenplay_and_article",
        description="Mixed screenplay scene (slugline, parenthetical, dialogue) plus Markdown technical note.",
        inline_en=_SCRIPT_SCREENPLAY_SAMPLE,
        script_format="screenplay",
        diagnostic_questions=[
            "Are the screenplay slugline (INT. ARCHIVE VAULT - NIGHT), Markdown heading (#), and inline code spans (`shaula_cache`, `analysis.json`) preserved cleanly?",
            "Is the spoken dialogue crisp and natural in Literary MSA while Maya (f.) and Omar (m.) genders stay accurate?",
        ],
    ),
)


def get_slices(
    suite: Literal["dev", "heldout", "scripts"] = "dev",
    only_ids: list[str] | None = None,
) -> tuple[EvalSlice, ...]:
    """Return slices for `dev`, `heldout`, or `scripts`, optionally filtered by slice IDs."""
    if suite == "dev":
        pool = DEV_SLICES
    elif suite == "heldout":
        pool = HELDOUT_SLICES
    else:
        pool = SCRIPT_SLICES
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
