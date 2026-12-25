"""Golden 20-passage Anti-‘Aranjiyyah benchmark suite."""

from __future__ import annotations

from typing import Any

from qalam.style.linter import lint_arabic_text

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


def run_aranjiyyah_benchmark() -> dict[str, Any]:
    """Run the Anti-‘Aranjiyyah linter across the 20-passage golden benchmark suite."""
    clean_results: list[dict[str, Any]] = []
    dirty_results: list[dict[str, Any]] = []

    for label, text in CLEAN_PASSAGES:
        report = lint_arabic_text(text)
        clean_results.append(
            {
                "id": label,
                "score": report.score,
                "findings": len(report.findings),
            }
        )

    for label, text in DIRTY_PASSAGES:
        report = lint_arabic_text(text)
        dirty_results.append(
            {
                "id": label,
                "score": report.score,
                "findings": len(report.findings),
            }
        )

    clean_avg = sum(r["score"] for r in clean_results) / len(clean_results)
    dirty_avg = sum(r["score"] for r in dirty_results) / len(dirty_results)
    fp_clean = sum(r["findings"] for r in clean_results)
    detected_dirty = sum(1 for r in dirty_results if r["findings"] > 0)

    return {
        "clean_avg": round(clean_avg, 2),
        "dirty_avg": round(dirty_avg, 2),
        "separation_margin": round(clean_avg - dirty_avg, 2),
        "false_positives_on_clean": fp_clean,
        "detection_rate_on_dirty": round(detected_dirty / len(dirty_results), 3),
        "clean_results": clean_results,
        "dirty_results": dirty_results,
    }
