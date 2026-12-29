"""4-tier adversarial Anti-‘Aranjiyyah benchmark, real-chapter stylometrics & blind LLM judge."""

from __future__ import annotations

import math
import re
from typing import TYPE_CHECKING, Any

from shoula.llm.base import extract_json_object
from shoula.llm.factory import create_provider
from shoula.models import LLMMessage
from shoula.style.arabic_morph import light10_stem, normalize_arabic
from shoula.style.linter import lint_arabic_text

if TYPE_CHECKING:
    from shoula.pipeline.engine import TranslationPipeline

_AR_WORD_RE = re.compile(r"[\u0621-\u064A]+")
_DIALOGUE_RE = re.compile(r"«([^»]+)»")
_SENT_SPLIT_RE = re.compile(r"[.!؟\n]+")
_CONNECTOR_START_RE = re.compile(
    r"^(?:و|ف|ثم\s|إذ\s|بل\s|لكن|غير\s+أن|بينما|فلما|وما\s+إن|وقد\s|غير\s)"
)

# Tier 1: Authentic Literary Modern Standard Arabic (must score 100, 0 false positives)
CLEAN_PASSAGES: list[tuple[str, str]] = [
    (
        "clean_01_action",
        "ما إن انقشع عمود الدخان حتى اعترى رام شعورٌ نادرٌ بالعجز، ففتحت عينيها القرمزيتين تحدّق في الفراغ الذي ابتلع رفاقها.",
    ),
    (
        "clean_02_dialogue",
        "رمقته ريم بنظرةٍ باردةٍ يشوبها الحذر، ثم قالت بصوتٍ خافت: «ما شأنك بي؟ ومن أين تعرف اسمي؟»",
    ),
    (
        "clean_03_emotion",
        "قسا قلب سوبارو لحظةً إذ استذكر برج مراقبة الثريا، ثم استجمع أنفاسه وأومأ برأسه عزماً على المضيّ.",
    ),
    (
        "clean_04_description",
        "تراكمت السحب فوق غابة بادهايم، وهبّت ريحٌ جافةٌ تحمل غبار الكثبان البعيدة، فلم يُسمع إلا حفيف الأشجار.",
    ),
    (
        "clean_05_causation",
        "أبكاه الخبر حتى اختنقت أنفاسه، غير أنّه كفكف دموعه سريعاً حين التفتت إليه إميليا باسمةً تُشدّ من أزره.",
    ),
    (
        "clean_06_elative",
        "إنها أجملُ مَن في المجلس وأكثرهم حنكةً، لكنها أبت إلا أن تزن الناس بميزان الصدق والشجاعة.",
    ),
    (
        "clean_07_passive_to_active",
        "أنقذته ريم قبل أن يهوي في الهاوية، فنجا من موتٍ محققٍ في قلب إمبراطورية فولاكيا.",
    ),
    (
        "clean_08_time_adverb",
        "انتظر يومين في أطراف الغابة طوال الليل والنهار، وما لاح في الأفق سوى ظلّ عابر.",
    ),
    (
        "clean_09_short_register",
        "سكت فينسنت برهةً، ثم قال بنبرةٍ لا تقبل المراجعة: «الضعف هنا جريمةٌ، والبقاء للأقوى.»",
    ),
    (
        "clean_10_concise_logic",
        "فكّر سوبارو مليّاً فيما جرى، فعلم أنّه لا نجاة له إلا بمواجهة الحقيقة، ومهما تكن خطورتها فلن يتراجع.",
    ),
]

# Tier 2: Hard valid Arabic false-friend traps (look similar to rules, MUST have 0 false positives)
FALSE_FRIEND_TRAPS: list[tuple[str, str]] = [
    (
        "trap_01_qama_min",
        "قام سوبارو من مجلسه مسرعاً حين سمع صياحاً في الخارج.",
    ),
    (
        "trap_02_tamma_intrans",
        "تمّ الأمر كما أرادت إميليا، فانفرجت أساريرها.",
    ),
    (
        "trap_03_single_kullama",
        "كلما اشتدّ الخطب، ازداد سوبارو ثباتاً وعزماً.",
    ),
    (
        "trap_04_jaala_noun",
        "جعل الله في الصبر فرجاً قريباً لمن صدق عزمه.",
    ),
    (
        "trap_05_akhadha_sayf",
        "أخذ سوبارو سيفه ومضى نحو أطراف الغابة المظلمة.",
    ),
    (
        "trap_06_ata_kitab",
        "أعطى القائدُ الجنديَّ كتاباً مختوماً وطلب منه المسير فجراً.",
    ),
    (
        "trap_07_shaara_phys",
        "شعر ببرد الندى يلامس كفّيه، فالتفت يبحث عن مأوى.",
    ),
    (
        "trap_08_kana_plain",
        "كان في الغابة سكونٌ ثقيلٌ يبعث على الريبة.",
    ),
    (
        "trap_09_faqat_once",
        "لم يبقَ في الكيس سوى رغيفٍ واحدٍ فقط، فاقتسماه بصمت.",
    ),
    (
        "trap_10_qaddama_concrete",
        "قدّم التاجرُ للضيف كأساً من الماء البارد ورحّب به.",
    ),
]

# Tier 3: Subtle fluent-looking AI translatese (each MUST be detected)
SUBTLE_TRANSLATESE: list[tuple[str, str]] = [
    (
        "subtle_01_double_kullama",
        "كلما اقترب من الغابة كلما اشتدّ خوفه من الظلال المتحركة.",
    ),
    (
        "subtle_02_kana_hunaka",
        "كان هناك صمتٌ مريب، ولم يخفِ عن حقيقة أن أحدهم يراقبهما.",
    ),
    (
        "subtle_03_al_amr_alladhi",
        "انقطع الحبل فجأة، الأمر الذي جعله يفقد توازنه؛ بمعنى آخر، هوى إلى القاع.",
    ),
    (
        "subtle_04_lam_yastati_man",
        "لم يستطع منع نفسه من الالتفات حين سمع خطواتٍ خلفه.",
    ),
    (
        "subtle_05_shaara_emotion",
        "شعر بالخوف في أعماقه بينما شعرت ريم بالغضب الشديد.",
    ),
    (
        "subtle_06_yajid_nafsahu",
        "وجد نفسه مضطراً إلى الفرار رغم أن الخطة نجحت إلى حد ما.",
    ),
    (
        "subtle_07_ittakhadha_qarar",
        "اتخذ قراراً سريعاً بالمضيّ من أجل أن يصل قبل حلول الظلام.",
    ),
    (
        "subtle_08_qaddama_light",
        "قدّم مساعدة صادقة لرفيقه، وكنتيجة لتلك الشجاعة نجا كلاهما.",
    ),
    (
        "subtle_09_naw_min",
        "بدا عليه نوع من الارتباك، لكنه سيخرج من المأزق بطريقة أو بأخرى.",
    ),
    (
        "subtle_10_bi_sabab_haqiqat",
        "تأخّر كثيراً بسبب حقيقة أن الطريق كان مغلقاً نوعاً ما.",
    ),
]

# Tier 4: Heavy multi-category ‘Aranjiyyah (must score low, 100% detection)
DIRTY_PASSAGES: list[tuple[str, str]] = [
    (
        "dirty_01_qam_tamma",
        "قام سوبارو بالتفكير طويلاً، ثم تم إنقاذه من قِبل ريم قبل أن يفقد وعيه.",
    ),
    (
        "dirty_02_prepositions",
        "بالرغم من تعبه، انتظر لمدة يومين وتمكّن من الفرار من خلال النافذة.",
    ),
    (
        "dirty_03_morph_became",
        "أصبح قلبه قاسياً وأصبح وجهه بارداً، وكلامها جعله يبكي لأنه الأكثر جمالاً.",
    ),
    (
        "dirty_04_cliches",
        "وبالتالي وفقاً لما قيل، ومن الجدير بالذكر أن هذا في نهاية المطاف لعب دوراً كبيراً.",
    ),
    (
        "dirty_05_light_verbs",
        "أخذ نفساً عميقاً وأعطاها نظرة حادة، ثم هزّ رأسه بالموافقة مع ابتسامة على وجهه.",
    ),
    (
        "dirty_06_as_a_regardless",
        "بغض النظر عن خطورته، مضى كفارس في نفس الوقت الذي كان الوضع تحت السيطرة.",
    ),
    (
        "dirty_07_not_only_but_also",
        "ليس فقط أن الخطة نجحت بل أيضاً أعطاه القائد الضوء الأخضر دون أدنى شك.",
    ),
    (
        "dirty_08_idioms",
        "من ناحية أخرى، كان هذا نقطة تحوّل والانطباع الأول كان سيئاً بشكل كبير على مستوى العلاقة.",
    ),
    (
        "dirty_09_typography",
        'قالت ريم, "من أنت? لماذا تتبعني;"',
    ),
    (
        "dirty_10_density_mixed",
        "سوف أنتظرك فقط هنا فقط لأنني فقط أريد ذلك وسوف أفعل وسوف أمضي وسوف أعود بطريقة ما لهذا السبب.",
    ),
]


def _score_tier(passages: list[tuple[str, str]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for label, text in passages:
        report = lint_arabic_text(text)
        results.append(
            {
                "id": label,
                "score": report.score,
                "findings": len(report.findings),
                "matched": [f.rule_id for f in report.findings],
            }
        )
    return results


def run_aranjiyyah_benchmark() -> dict[str, Any]:
    """Run the 40-passage, 4-tier adversarial Anti-‘Aranjiyyah benchmark suite."""
    clean_results = _score_tier(CLEAN_PASSAGES)
    trap_results = _score_tier(FALSE_FRIEND_TRAPS)
    subtle_results = _score_tier(SUBTLE_TRANSLATESE)
    dirty_results = _score_tier(DIRTY_PASSAGES)

    clean_avg = sum(r["score"] for r in clean_results) / len(clean_results)
    trap_avg = sum(r["score"] for r in trap_results) / len(trap_results)
    subtle_avg = sum(r["score"] for r in subtle_results) / len(subtle_results)
    dirty_avg = sum(r["score"] for r in dirty_results) / len(dirty_results)

    fp_clean = sum(r["findings"] for r in clean_results)
    fp_traps = sum(r["findings"] for r in trap_results)
    detected_subtle = sum(1 for r in subtle_results if r["findings"] > 0)
    detected_dirty = sum(1 for r in dirty_results if r["findings"] > 0)

    # Binary passage-level classification: positive = defective (subtle/dirty)
    tp = detected_subtle + detected_dirty
    fn = (len(subtle_results) + len(dirty_results)) - tp
    fp_passages = sum(1 for r in clean_results + trap_results if r["findings"] > 0)
    precision = tp / max(tp + fp_passages, 1)
    recall = tp / max(tp + fn, 1)
    f1 = (2 * precision * recall) / max(precision + recall, 1e-9)

    return {
        "clean_avg": round(clean_avg, 2),
        "trap_avg": round(trap_avg, 2),
        "subtle_avg": round(subtle_avg, 2),
        "dirty_avg": round(dirty_avg, 2),
        "separation_margin": round(clean_avg - dirty_avg, 2),
        "subtle_margin": round(min(clean_avg, trap_avg) - subtle_avg, 2),
        "false_positives_on_clean": fp_clean,
        "false_positives_on_traps": fp_traps,
        "detection_rate_on_subtle": round(detected_subtle / len(subtle_results), 3),
        "detection_rate_on_dirty": round(detected_dirty / len(dirty_results), 3),
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1_score": round(f1, 3),
        "clean_results": clean_results,
        "trap_results": trap_results,
        "subtle_results": subtle_results,
        "dirty_results": dirty_results,
    }


def evaluate_chapter_stylometrics(ar_text: str, draft_text: str = "") -> dict[str, Any]:
    """Compute real-chapter Arabic literary stylometrics (non-saturating craft evaluation)."""
    lint = lint_arabic_text(ar_text)
    words = _AR_WORD_RE.findall(ar_text)
    ar_words = len(words)
    calques_per_1k = len(lint.findings) / max(ar_words / 1000.0, 0.001)

    # 1. Moving-Average Type-Token Ratio (MATTR-100) on Light10 stems
    stems = [light10_stem(w) for w in words]
    window = 100
    if len(stems) >= window:
        step = 20
        ttrs = [
            len(set(stems[i : i + window])) / window
            for i in range(0, len(stems) - window + 1, step)
        ]
        mattr_100 = sum(ttrs) / len(ttrs)
    elif stems:
        mattr_100 = len(set(stems)) / len(stems)
    else:
        mattr_100 = 0.0

    # 2. Sentence length mean & rhythm burstiness (CV)
    sents = [
        len(_AR_WORD_RE.findall(s))
        for s in _SENT_SPLIT_RE.split(ar_text)
        if len(_AR_WORD_RE.findall(s)) >= 3
    ]
    if sents:
        mean_s = sum(sents) / len(sents)
        var_s = sum((x - mean_s) ** 2 for x in sents) / len(sents)
        cv_s = math.sqrt(var_s) / max(mean_s, 1e-6)
    else:
        mean_s = 0.0
        cv_s = 0.0

    # 3. Syndetic Arabic cohesion (sentences opening with natural Arabic connectors)
    raw_paras = [
        p.strip()
        for p in re.split(r"\n\s*\n", ar_text.replace("\r\n", "\n"))
        if p.strip() and not p.strip().startswith("«")
    ]
    narration_paras = [p for p in raw_paras if len(_AR_WORD_RE.findall(p)) >= 4]
    if narration_paras:
        conn_hits = sum(1 for p in narration_paras if _CONNECTOR_START_RE.search(p))
        syndetic_cohesion = conn_hits / len(narration_paras)
    else:
        syndetic_cohesion = 0.0

    # 4. Dialogue vs narration register divergence (stem Jaccard distance)
    dialogue_text = " ".join(_DIALOGUE_RE.findall(ar_text))
    narration_text = _DIALOGUE_RE.sub(" ", ar_text)
    d_stems = {light10_stem(w) for w in _AR_WORD_RE.findall(normalize_arabic(dialogue_text))}
    n_stems = {light10_stem(w) for w in _AR_WORD_RE.findall(normalize_arabic(narration_text))}
    if d_stems and n_stems:
        jaccard = len(d_stems & n_stems) / max(len(d_stems | n_stems), 1)
        voice_divergence = 1.0 - jaccard
    else:
        voice_divergence = 0.0

    # 5. Draft → Final calque reduction delta
    draft_delta = 0.0
    if draft_text.strip():
        d_lint = lint_arabic_text(draft_text)
        d_words = max(len(_AR_WORD_RE.findall(draft_text)), 1)
        draft_rate = len(d_lint.findings) / (d_words / 1000.0)
        draft_delta = draft_rate - calques_per_1k

    # Composite Craft Score (intentionally calibrated so 95+ requires exceptional prose)
    # Weights: purity 35, lexical richness (MATTR) 25, rhythm CV 15, cohesion 10, voice div 15
    purity_pts = max(0.0, 35.0 - calques_per_1k * 4.5)
    mattr_pts = min(25.0, max(0.0, (mattr_100 - 0.65) / 0.22 * 25.0))
    rhythm_pts = min(15.0, max(0.0, 15.0 - abs(cv_s - 0.65) * 28.0))
    cohesion_pts = min(10.0, max(0.0, (syndetic_cohesion / 0.45) * 10.0))
    voice_pts = min(15.0, max(0.0, (voice_divergence / 0.85) * 15.0))
    craft_score = round(min(100.0, purity_pts + mattr_pts + rhythm_pts + cohesion_pts + voice_pts), 1)

    return {
        "ar_words": ar_words,
        "findings": len(lint.findings),
        "aranjiyyah_score": lint.score,
        "calques_per_1k": round(calques_per_1k, 2),
        "mattr_100": round(mattr_100, 3),
        "sentence_mean_words": round(mean_s, 1),
        "sentence_rhythm_cv": round(cv_s, 3),
        "syndetic_cohesion": round(syndetic_cohesion, 3),
        "voice_divergence": round(voice_divergence, 3),
        "draft_to_final_delta": round(draft_delta, 2),
        "craft_score": craft_score,
    }


def benchmark_project_corpus(pipeline: TranslationPipeline) -> list[dict[str, Any]]:
    """Run stylometric evaluation on every translated chapter in a Shoula project."""
    rows: list[dict[str, Any]] = []
    for cid in pipeline.list_chapters():
        cdir = pipeline.chapter_dir(cid)
        final_p = cdir / "final.md"
        if not final_p.exists():
            continue
        draft_p = cdir / "draft.md"
        ar_text = final_p.read_text(encoding="utf-8")
        draft_text = draft_p.read_text(encoding="utf-8") if draft_p.exists() else ""
        metrics = evaluate_chapter_stylometrics(ar_text, draft_text=draft_text)
        metrics["chapter_id"] = cid
        rows.append(metrics)
    return rows


def _sample_parallel_excerpts(
    en_paras: list[str],
    jp_paras: list[str],
    ar_paras: list[str],
    *,
    window_size: int = 10,
) -> str:
    """Sample opening, mid-chapter, and climax windows for blind adversarial judging."""
    n = len(ar_paras)
    if n == 0:
        return ""
    starts = sorted({0, max(0, n // 2 - window_size // 2), max(0, n - window_size)})
    blocks: list[str] = []
    for idx, s in enumerate(starts, start=1):
        e = min(n, s + window_size)
        ar_seg = "\n\n".join(ar_paras[s:e])
        en_seg = "\n\n".join(en_paras[s : min(len(en_paras), e)]) if en_paras else ""
        jp_seg = "\n\n".join(jp_paras[s : min(len(jp_paras), e)]) if jp_paras else ""
        blocks.append(
            f"### EXCERPT {idx} (paragraphs {s + 1}-{e})\n"
            f"[EN]\n{en_seg[:1400]}\n\n"
            f"[JP]\n{jp_seg[:900]}\n\n"
            f"[ARABIC TRANSLATION TO CRITIQUE]\n{ar_seg[:1800]}"
        )
    return "\n\n---\n\n".join(blocks)


def judge_chapter_literary_quality(
    pipeline: TranslationPipeline,
    chapter_id: str,
    *,
    judge_spec: str = "gemini:gemini-3.1-flash-lite",
    provider_override: str | None = None,
) -> dict[str, Any]:
    """Run an unforgiving blind Arabic literary critic judge (0% Claude quota by default)."""
    from shoula.pipeline.engine import split_paragraphs

    cdir = pipeline.chapter_dir(chapter_id)
    final_p = cdir / "final.md"
    if not final_p.exists():
        raise FileNotFoundError(f"No final.md found for {chapter_id!r}")

    ar_paras = split_paragraphs(final_p.read_text(encoding="utf-8"))
    en_paras = (
        split_paragraphs((cdir / "source_en.txt").read_text(encoding="utf-8"))
        if (cdir / "source_en.txt").exists()
        else []
    )
    jp_paras = (
        split_paragraphs((cdir / "source_jp.txt").read_text(encoding="utf-8"))
        if (cdir / "source_jp.txt").exists()
        else []
    )
    excerpts = _sample_parallel_excerpts(en_paras, jp_paras, ar_paras)

    if provider_override == "mock":
        return {
            "chapter_id": chapter_id,
            "judge_model": "mock:judge",
            "fidelity": 82,
            "aranjiyyah_purity": 85,
            "literary_elegance": 79,
            "character_voice": 81,
            "cohesion_grammar": 84,
            "literary_score": 82,
            "verdict": "Mock blind critic evaluation.",
            "critiques": [
                {
                    "quote": ar_paras[0][:60] if ar_paras else "",
                    "issue": "نموذج تجريبي: يمكن تكثيف الإيقاع السردي.",
                    "better_ar": "صياغة أدبية أوجز وأشدّ إحكاماً.",
                }
            ],
        }

    if ":" in judge_spec:
        provider_name, model_name = judge_spec.split(":", 1)
    else:
        provider_name, model_name = judge_spec, ""
    provider = create_provider(provider_name.strip(), model_name.strip() or None)

    sys_prompt = (
        "أنت ناقد أدبي عربي صارم ومتشدّد، خبير في كتاب «العرنجية» لأحمد الغامدي، "
        "وفي أسلوب الفصحى الأدبية الرفيعة (مثل المنفلوطي والرافعي).\n"
        "قواعد التحكيم الصارمة:\n"
        "1. لا تُجامل أبداً. الترجمة الجيدة النظيفة بالذكاء الاصطناعي تنال عادةً بين 74 و84.\n"
        "2. لا تمنح 90+ إلا إذا قُرئت المقاطع وكأنها بقلم روائي عربي قدير بلا أدنى رائحة ترجمة.\n"
        "3. يجب أن تذكر 3 إلى 5 عيوب ملموسة أو جمل قابلة للترقية الأدبية مع اقتباس عربي حرفي واقتراح صياغة أرفع.\n"
        "4. أعد كائن JSON فقط بهذه المفاتيح بالضبط:\n"
        '{"fidelity": int, "aranjiyyah_purity": int, "literary_elegance": int, '
        '"character_voice": int, "cohesion_grammar": int, "literary_score": int, '
        '"verdict": "خلاصة نقدية عربية في جملتين", '
        '"critiques": [{"quote": "...", "issue": "...", "better_ar": "..."}]}'
    )
    user_prompt = f"قيّم هذه المقاطع الثلاثة من الفصل `{chapter_id}` بنقدٍ صارم وصادق:\n\n{excerpts}"

    resp = provider.complete(
        [
            LLMMessage(role="system", content=sys_prompt),
            LLMMessage(role="user", content=user_prompt),
        ],
        temperature=0.2,
        max_tokens=4096,
        json_mode=True,
    )
    data = extract_json_object(resp.content)
    return {
        "chapter_id": chapter_id,
        "judge_model": f"{resp.provider}:{resp.model}",
        "fidelity": int(data.get("fidelity", 0)),
        "aranjiyyah_purity": int(data.get("aranjiyyah_purity", 0)),
        "literary_elegance": int(data.get("literary_elegance", 0)),
        "character_voice": int(data.get("character_voice", 0)),
        "cohesion_grammar": int(data.get("cohesion_grammar", 0)),
        "literary_score": int(data.get("literary_score", 0)),
        "verdict": str(data.get("verdict", "")),
        "critiques": list(data.get("critiques", []))[:5],
    }
