"""Tests for the automated translation quality auditor and Syosetsu multi-chapter importer."""

import httpx

from shoula.io.syosetsu import fetch_syosetsu_episodes
from shoula.style.auditor import audit_translation_text


def test_auditor_detects_script_leaks_duplicates_and_low_ratio() -> None:
    src_en = " ".join(["Subaru ran through the dark jungle searching for Rem."] * 15)
    dirty_ar = (
        "ركض سوبارو في الغابة المظلمة يبحث عن ريم وهو يلهث من شدة التعب والخوف.\n\n"
        "ركض سوبارو في الغابة المظلمة يبحث عن ريم وهو يلهث من شدة التعب والخوف.\n\n"
        "ثم قال word 魔女の残り香 فجأة."
    )
    rep = audit_translation_text("ch-bad", dirty_ar, source_en=src_en)
    assert rep.score < 70
    assert rep.jp_leaks == ["魔女の残り香"]
    assert rep.latin_leaks == ["word"]
    assert len(rep.duplicates) == 1
    assert rep.ar_en_ratio is not None and rep.ar_en_ratio < 0.55


def test_auditor_grades_clean_translation_high() -> None:
    src_en = " ".join(["Subaru ran through the dark jungle searching for Rem."] * 8)
    clean_ar = (
        "عدا سوبارو بين أشجار الغابة المظلمة ينادي ريم بلهفة.\n\n"
        "ثقلت أنفاسه وتصبّب عرقه، غير أنّه لم يتوقف عن البحث لحظةً واحدة.\n\n"
        "تذكّر وجهها الباسم في برج مراقبة الثريا، فازداد إصراراً على بلوغها.\n\n"
        "لم يكن في صدره إلا خوفٌ واحد: أن يسبق الخطرُ خطواته إليها.\n\n"
        "ناداها من أعماق قلبه بصوتٍ مبحوح، فابتلع الصمتُ نداءه بين الجذوع."
    )
    rep = audit_translation_text("ch-good", clean_ar, source_en=src_en)
    assert rep.grade in {"A+", "A"}
    assert rep.jp_leaks == []
    assert rep.latin_leaks == []
    assert rep.duplicates == []


def test_fetch_syosetsu_episodes_with_mock_transport() -> None:
    sample_html = (
        "<html><body>"
        '<h1 class="p-novel__title">第七章２ 『獣追い』</h1>'
        '<div id="novel_honbun"><p>スバルは目を覚ました。</p><p>森の中だった。</p></div>'
        "</body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert "ncode.syosetu.com/n2267be/" in str(request.url)
        return httpx.Response(200, text=sample_html)

    eps = fetch_syosetsu_episodes(
        "n2267be",
        499,
        2,
        delay_sec=0.0,
        transport=httpx.MockTransport(handler),
    )
    assert len(eps) == 2
    assert eps[0]["episode"] == 499
    assert "獣追い" in eps[0]["title"]
    assert "スバルは目を覚ました。" in eps[0]["text"]
