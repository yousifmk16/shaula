"""Tests for Light10 Arabic morphological glossary matcher, boundary dedup, and typography dash fixes."""

from shaula.models import CharacterStore, GlossaryEntry, GlossaryStore
from shaula.pipeline.dedup import deduplicate_boundary, detect_chapter_duplicates
from shaula.style.arabic_morph import light10_stem, phrase_matches_morphologically
from shaula.style.linter import check_glossary_adherence, lint_arabic_text
from shaula.style.typography import normalize_arabic_typography


def test_light10_stem_and_morphological_glossary_matching() -> None:
    assert light10_stem("العينان") == light10_stem("بعينين")
    assert phrase_matches_morphologically(
        "العينان ثلاثيتا البياض",
        "نظر إليه بعينين ثلاثيتي البياض تبعثان على الريبة.",
    )
    assert phrase_matches_morphologically(
        "تنين الأرض",
        "اطمأنت إميليا على التنينة الأرضية السوداء.",
    )
    assert not phrase_matches_morphologically(
        "برج مراقبة الثريا",
        "سار سوبارو وحيداً في الغابة المظلمة.",
    )

    glossary = GlossaryStore(
        entries=[
            GlossaryEntry(en="Sanpakugan", jp="三白眼", ar="العينان ثلاثيتا البياض", status="approved")
        ]
    )
    warnings = check_glossary_adherence(
        ar_text="كان يحدّق بعينين ثلاثيتي البياض.",
        source_en="His sanpakugan glared fiercely.",
        source_jp="彼の三白眼が鋭く睨んだ。",
        glossary=glossary,
        characters=CharacterStore(),
    )
    assert warnings == []


def test_deduplicate_boundary_and_detect_duplicates() -> None:
    prev = [
        "استيقظ سوبارو في الغابة الكثيفة.",
        "سمع من رام في الحجرة الخضراء كيف دار قتالها المميت مع النهم.",
        "فانساب معظم عبء الألم عن رام إلى ريم.",
    ]
    nxt = [
        "سمع في الحجرة الخضراء عن القتال المميت الذي خاضته رام ضد النهم.",
        "فانساب معظم عبء الألم عن رام إلى ريم.",
        "ثم نهض سوبارو متثاقلاً يبحث عنها بين الأشجار.",
    ]
    cleaned, removed = deduplicate_boundary(prev, nxt, window=4, threshold=0.5)
    assert removed == 2
    assert cleaned == ["ثم نهض سوبارو متثاقلاً يبحث عنها بين الأشجار."]

    dups = detect_chapter_duplicates(prev + nxt)
    assert len(dups) >= 1


def test_typography_normalizes_jp_bars_and_mixed_punct() -> None:
    raw = "«ما هذا――!؟» قال سوبارو―وهو يتراجع."
    fixed, count = normalize_arabic_typography(raw)
    assert count >= 3
    assert "――" not in fixed
    assert "―" not in fixed
    assert "!؟" not in fixed
    assert "؟!" in fixed
    assert "—" in fixed


def test_lex_awwalan_wa_qabl_detected() -> None:
    rep = lint_arabic_text("أولاً وقبل كل شيء، من أنت؟")
    assert any(f.rule_id == "lex_awwalan_wa_qabl" for f in rep.findings)


def test_broken_plural_matching() -> None:
    assert phrase_matches_morphologically(
        "رئيس أساقفة الخطيئة",
        "لم يثُر في صدره غير الغضب على رؤساء أساقفة الخطيئة.",
    )
    assert phrase_matches_morphologically(
        "رئيس أساقفة الخطيئة",
        "نحّى يد الصغيرة—رئيسةِ أساقفة الخطيئة لويس أرنيب.",
    )
    assert phrase_matches_morphologically(
        "التنين الأرضي",
        "هاجمت القافلةَ تنانين أرضية شرسة.",
    )


def test_detect_chapter_duplicates_ignores_short_dialogue() -> None:
    paras = [
        "استيقظ سوبارو في الغابة المظلمة وهو يلتقط أنفاسه بصعوبة.",
        "«خذ! بياتريس! على محمل! الجد! يا ترى!»",
        "تقدّم خطوة إلى الأمام ثم نظر حوله بحثاً عن أثر.",
        "«خذ! بياتريس! على محمل! الجد! يا ترى!»",
    ]
    assert detect_chapter_duplicates(paras) == []

    # Long quoted dialogue (>= 70 chars) should still be flagged as duplicate
    long_line = (
        "«هذه جملة طويلة جداً ومتكررة بشكل غير مقصود عند حدود المقطع "
        "ويجب أن يكتشفها المدقق فوراً دون تجاهل.»"
    )
    assert len(detect_chapter_duplicates([long_line, "فقرة فاصلة بين الجملتين.", long_line])) == 1


def test_root_waw_broken_plural_and_speaker_prefixed_sound_effect() -> None:
    assert light10_stem("وحوش") == "وحش"
    assert phrase_matches_morphologically(
        "وحش الساحرة",
        "وقد أثار وحوش الساحرة أشدّ الإثارة في الطريق.",
    )
    sfx_paras = [
        "وحش الساحرة الثعباني: «— ϡϡ!!»",
        "اندفع سوبارو متجنباً الضربة في اللحظة الأخيرة.",
        "وحش الساحرة الثعباني: «— ϡϡ؟!»",
    ]
    assert detect_chapter_duplicates(sfx_paras) == []
