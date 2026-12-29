"""Tests for the deterministic Anti-‘Aranjiyyah linter and glossary checker."""

from shoula.models import CharacterProfile, CharacterStore, GlossaryEntry, GlossaryStore
from shoula.style.linter import check_glossary_adherence, lint_arabic_text


def test_detects_aranjiyyah_across_categories() -> None:
    dirty = (
        "انتظرت لمدة يومين بالرغم من التعب، ومن خلال النافذة رأيت أن الوضع أصبح قاسياً.\n"
        "كلامه جعله يبكي لأنه الأكثر جمالاً، ثم قام بالتفكير وتم إنقاذه من قِبل ريم.\n"
        "وبالتالي وفقاً لما قيل، الجدير بالذكر أن هذا في نهاية المطاف لعب دوراً كبيراً."
    )
    report = lint_arabic_text(dirty)
    assert report.score < 50
    categories = set(report.category_counts)
    assert "grammar_prepositions" in categories
    assert "morphology_verbs" in categories
    assert "lexicon_cliches" in categories
    assert "narrative_syntax" in categories
    matched = " ".join(f.matched_text for f in report.findings)
    assert "لمدة يومين" in matched
    assert "من خلال" in matched
    assert "جعله يبكي" in matched
    assert "قام بالتفكير" in matched
    assert "من قِبل" in matched


def test_authentic_arabic_prose_scores_high() -> None:
    clean = (
        "نهض سوبارو من فوق التراب الرطب متثاقلاً، يتفحّص ما حوله بوجلٍ بينما انحسر الدخان عن أشجار الغابة.\n\n"
        "قسا قلبه لحظةً إذ استذكر برج مراقبة الثريا، غير أنّه كتم أنفاسه والتفت إلى ريم التي رمقته بحذر.\n\n"
        "أنقذته ريم من السقوط، فنجا من موتٍ محققٍ في قلب إمبراطورية فولاكيا."
    )
    report = lint_arabic_text(clean)
    assert report.score >= 95
    assert len(report.findings) == 0


def test_glossary_adherence_warns_on_missing_term() -> None:
    glossary = GlossaryStore(
        entries=[
            GlossaryEntry(
                en="Pleiades Watchtower",
                jp="プレアデス監視塔",
                ar="برج مراقبة الثريا",
                category="location",
                status="approved",
            )
        ]
    )
    characters = CharacterStore(
        characters=[
            CharacterProfile(
                name_en="Natsuki Subaru",
                name_jp="ナツキ・スバル",
                name_ar="ناتسوكي سوبارو",
                gender="ذكر",
                status="approved",
            )
        ]
    )
    warnings = check_glossary_adherence(
        ar_text="استيقظ الشاب وحيداً في الغابة.",
        source_en="Subaru woke up far from the Pleiades Watchtower.",
        source_jp="スバルはプレアデス監視塔から遠く離れて目を覚ました。",
        glossary=glossary,
        characters=characters,
    )
    assert len(warnings) == 2
    assert any("برج مراقبة الثريا" in w for w in warnings)
    assert any("ناتسوكي سوبارو" in w for w in warnings)


def test_generic_character_title_requires_full_phrase() -> None:
    characters = CharacterStore(
        characters=[
            CharacterProfile(
                name_en="Masked Man",
                name_jp="仮面の男",
                name_ar="الرجل الملثم",
                gender="ذكر",
                status="approved",
            )
        ]
    )
    # Generic English word "man" must NOT falsely trigger "Masked Man"
    no_warn = check_glossary_adherence(
        ar_text="كان يقاتل وحده في الغابة.",
        source_en="He was a dangerous man standing in the forest.",
        source_jp="",
        glossary=GlossaryStore(),
        characters=characters,
    )
    assert no_warn == []

    # Actual "Masked Man" phrase MUST still warn if translation omits him
    warn = check_glossary_adherence(
        ar_text="كان يقاتل وحده في الغابة.",
        source_en="The Masked Man lowered his sword silently.",
        source_jp="",
        glossary=GlossaryStore(),
        characters=characters,
    )
    assert len(warn) == 1
    assert "الرجل الملثم" in warn[0]


def test_glossary_aliases_accepted_without_warning() -> None:
    glossary = GlossaryStore(
        entries=[
            GlossaryEntry(
                en="Strongbow",
                jp="強弓",
                ar="القوس الحربي العاتي",
                aliases=["قوس شديدة", "قوس جبارة"],
                status="approved",
            )
        ]
    )
    warnings = check_glossary_adherence(
        ar_text="مرّ سهمٌ انطلق من قوسٍ شديدة فنسف جذع الشجرة.",
        source_en="",
        source_jp="強弓から放たれた矢が通り過ぎた。",
        glossary=glossary,
        characters=CharacterStore(),
    )
    assert warnings == []
