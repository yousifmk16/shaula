"""Tests for Arabic gender-agreement, guillemet-balance, and character-voice auditor."""

from shaula.models import CharacterProfile, CharacterStore
from shaula.style.auditor import audit_translation_text
from shaula.style.voice_audit import (
    audit_voice_consistency,
    check_gender_agreement,
    check_guillemet_balance,
    check_voice_markers,
)


def _sample_chars() -> CharacterStore:
    return CharacterStore(
        characters=[
            CharacterProfile(
                name_en="Natsuki Subaru",
                name_jp="ナツキ・スバル",
                name_ar="ناتسوكي سوبارو",
                gender="ذكر",
                status="approved",
            ),
            CharacterProfile(
                name_en="Rem",
                name_jp="レム",
                name_ar="ريم",
                gender="أنثى",
                status="approved",
            ),
            CharacterProfile(
                name_en="Beatrice",
                name_jp="ベアトリス",
                name_ar="بياتريس",
                gender="أنثى",
                voice_notes="تعادل لازمتها (〜かしら) بأساليب مثل «أظنّ ذلك» أو «يا ترى» أو «فيما أرى».",
                status="approved",
            ),
        ]
    )


def test_gender_agreement_catches_errors_and_avoids_transitive_false_positives() -> None:
    chars = _sample_chars()
    bad = "قال ريم بهدوء.\nفقال ريم ثم غادر.\nقالت سوبارو بضجر.\nنهضت سوبارو مسرعاً."
    mismatches = check_gender_agreement(bad, chars)
    assert len(mismatches) == 4

    good = (
        "قالت ريم بهدوء.\n"
        "قال سوبارو بحماس.\n"
        "سأل ريم عن مكانها.\n"
        "قال لريم ألا تخاف."
    )
    assert check_gender_agreement(good, chars) == []


def test_guillemet_balance_check() -> None:
    balanced = "«مرحباً يا ريم.»\n\n«أهلاً.» أجاب سوبارو."
    assert check_guillemet_balance(balanced) == []

    unbalanced = "«مرحباً يا ريم.\n\n«أهلاً.»"
    res = check_guillemet_balance(unbalanced)
    assert len(res) == 1
    assert res[0]["paragraph"] == 1
    assert res[0]["open_count"] == 1
    assert res[0]["close_count"] == 0


def test_voice_markers_preserved_and_missing() -> None:
    chars = _sample_chars()
    jp = "「仕方ないかしら。そう思うかしら。」"
    preserved = check_voice_markers("«لا حيلة في الأمر، يا ترى.»", "", jp, chars)
    assert len(preserved) == 1
    assert preserved[0]["status"] == "preserved"

    missing = check_voice_markers("«لا حيلة في الأمر على الإطلاق.»", "", jp, chars)
    assert len(missing) == 1
    assert missing[0]["status"] == "missing"


def test_auditor_integrates_voice_checks_and_penalties() -> None:
    chars = _sample_chars()
    rep = audit_translation_text(
        chapter_id="test-ch",
        ar_text="قال ريم: «أين أنت؟",
        source_en="",
        source_jp="",
        characters=chars,
    )
    assert len(rep.gender_mismatches) == 1
    assert len(rep.unbalanced_quotes) == 1
    assert rep.score < 90
    assert any("تعارض تذكير/تأنيث" in iss for iss in rep.issues)

    clean = audit_voice_consistency(
        "قالت ريم: «أنا هنا.»\n\nقال سوبارو: «الحمد لله.»",
        characters=chars,
    )
    assert clean.dialogue_ratio == 1.0
    assert clean.character_mentions["Rem"] == 1
    assert clean.character_mentions["Natsuki Subaru"] == 1
