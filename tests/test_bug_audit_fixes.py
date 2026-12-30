"""Regression tests for the 9 root-cause translation stack audit fixes."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from shoula.drop import translate_file
from shoula.engines.balagha import _trim_lines_to_budget
from shoula.engines.error_trap_memory import load_error_traps, retrieve_error_traps
from shoula.models import CharacterProfile, CharacterStore, GlossaryEntry, GlossaryStore
from shoula.pipeline.context_filter import filter_context_for_chunk
from shoula.pipeline.engine import TranslationPipeline
from shoula.skill_harness import (
    _has_fan_tl_speaker_prefixes,
    _is_stray_arabic_speaker_prefix,
    check_skill_workspace,
)
from shoula.style.linter import lint_arabic_text
from shoula.style.typography import normalize_arabic_typography
from shoula.style.voice_audit import check_gender_agreement


def test_project_bible_has_no_beatrice_contradiction_or_stale_miasma() -> None:
    chars_raw = Path("projects/rezero-arc7/characters.yaml").read_text(encoding="utf-8")
    gloss_raw = Path("projects/rezero-arc7/glossary.yaml").read_text(encoding="utf-8")
    assert "عبق الساحرة" not in chars_raw
    assert "عبق الساحرة" not in gloss_raw

    chars = yaml.safe_load(chars_raw)["characters"]
    beatrice = next(c for c in chars if c["name_en"] == "Beatrice")
    assert "لعمري" in beatrice["voice_notes"]
    assert "«أظنّ ذلك» أو «يا ترى»" not in beatrice["voice_notes"]

    patrasche = next(c for c in chars if c["name_en"] == "Patrasche")
    assert "تنينة الأرض" in patrasche["role"]

    gloss = yaml.safe_load(gloss_raw)["entries"]
    earth_dragon = next(e for e in gloss if e["en"] == "Earth Dragon")
    assert "تنينة الأرض" in earth_dragon["aliases"]


def test_error_traps_better_ar_are_clean_and_no_qatt_with_laysa() -> None:
    traps = load_error_traps()
    assert len(traps) >= 21
    for t in traps:
        better = str(t.get("better_ar", ""))
        assert not ("ليس" in better and "قط" in better), f"Bad قط with ليس in {t['id']}"
        report = lint_arabic_text(better)
        bad = [f for f in report.findings if f.severity in ("high", "medium")]
        assert bad == [], f"Trap {t['id']} better_ar triggered lint: {bad}"


def test_error_traps_no_generic_word_triggers_and_whole_line_trim() -> None:
    generic = "I do not know if she made it into the house like me, so come back and think."
    assert retrieve_error_traps(generic) == ""

    src = (
        "He made his hardship into a whip, lifted his own spirits, "
        "and gnashing his teeth together he faced the front, not even pausing."
    )
    out = retrieve_error_traps(src, mode="targeted")
    assert out
    for line in out.splitlines():
        assert line.startswith("- Avoid ")
        assert line.count("(") == line.count(")")

    # Whole-line budget helper never cuts a bullet mid-line
    sample = "- line one\n- line two is slightly longer\n- line three"
    trimmed = _trim_lines_to_budget(sample, 25)
    assert trimmed == "- line one"


def test_context_filter_uses_word_boundaries() -> None:
    glossary = GlossaryStore(
        entries=[
            GlossaryEntry(en="Mana", ar="المانا", status="approved"),
            GlossaryEntry(en="Gate", ar="البوابة", status="approved"),
        ]
    )
    chars = CharacterStore(
        characters=[
            CharacterProfile(name_en="Rem", name_ar="ريم", gender="أنثى", status="approved"),
            CharacterProfile(name_en="Ram", name_ar="رام", gender="أنثى", status="approved"),
        ]
    )
    # Use a >25-term/20-char trick? Just check directly via a 26-item padding so safety fallback doesn't trigger.
    glossary.entries.extend(
        GlossaryEntry(en=f"ZZTerm{i}", ar=f"مصطلح{i}", status="approved") for i in range(26)
    )
    chars.characters.extend(
        CharacterProfile(name_en=f"ZZChar{i}", name_ar=f"شخصية{i}", gender="ذكر", status="approved")
        for i in range(22)
    )

    tricky = "He trembled trying to remember the drama while managing to investigate."
    fg, fc = filter_context_for_chunk(tricky, "", [], glossary, chars)
    assert [e.en for e in fg.entries] == []
    assert [c.name_en for c in fc.characters] == []

    real = "Rem and Ram checked the Gate for Mana leaks."
    fg2, fc2 = filter_context_for_chunk(real, "", [], glossary, chars)
    assert {e.en for e in fg2.entries} == {"Mana", "Gate"}
    assert {c.name_en for c in fc2.characters} == {"Rem", "Ram"}


def test_drop_copies_project_error_traps_yaml(tmp_path: Path) -> None:
    proj_dir = tmp_path / "projects" / "rezero-arc7"
    proj_dir.mkdir(parents=True)
    pipe = TranslationPipeline("rezero-arc7", projects_dir=tmp_path / "projects")
    from shoula.models import ProjectConfig

    pipe.save_config(ProjectConfig(slug="rezero-arc7", title="Re:Zero"))
    (proj_dir / "error_traps.yaml").write_text(
        'traps:\n  - id: custom_drop_trap\n    category: aranjiyyah\n'
        '    triggers: ["subaru"]\n    bad_ar: "خطأ مخصص"\n'
        '    better_ar: "صواب مخصص"\n    rule: "test"\n',
        encoding="utf-8",
    )
    src = tmp_path / "ch.txt"
    src.write_text('Subaru spoke to Emilia about Rem.\n\nThey stayed alert.', encoding="utf-8")
    out = tmp_path / "ch.ar.txt"
    translate_file(
        src,
        out,
        projects_dir=tmp_path / "projects",
        provider_override="mock",
    )
    staged_traps = out.parent / ".shoula_work" / "ch" / "_attached_stage" / "rezero-arc7" / "error_traps.yaml"
    assert staged_traps.exists()
    assert "custom_drop_trap" in staged_traps.read_text(encoding="utf-8")


def test_check_skill_workspace_flags_stray_speaker_prefix_in_novel_mode(tmp_path: Path) -> None:
    pipe = TranslationPipeline("rezero-arc7", projects_dir=tmp_path / "proj")
    pipe.project_dir.mkdir(parents=True)
    wd = tmp_path / "work"
    wd.mkdir()
    meta = {
        "chapter_id": "test",
        "script_format": "novel",
        "expected_ids": ["P001", "P002"],
        "source_units": ['Subaru: "Wait!"', 'Beatrice: "No."'],
    }
    (wd / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    (wd / "batch_001.txt").write_text(
        "P001 | سوبارو: «انتظري!»\nP002 | «كلا.»\n",
        encoding="utf-8",
    )
    chk = check_skill_workspace(pipe, wd, strict_style_guards=True)
    assert any(f["id"] == "P001" and f["code"] == "stray-speaker-prefix" for f in chk["flags"])
    assert not any(f["id"] == "P002" for f in chk["flags"])


def test_present_tense_gender_agreement_and_guillemet_punctuation() -> None:
    chars = CharacterStore(
        characters=[
            CharacterProfile(name_en="Patrasche", name_ar="باتراش", gender="أنثى", status="approved"),
            CharacterProfile(name_en="Subaru", name_ar="سوبارو", gender="ذكر", status="approved"),
        ]
    )
    bad_hits = check_gender_agreement("يقف باتراش ثم تنهض سوبارو.", chars)
    assert len(bad_hits) == 2
    assert check_gender_agreement("تقف باتراش ثم ينهض سوبارو.", chars) == []

    norm, fixes = normalize_arabic_typography('قال «أهلاً», ثم سأل «حقاً»?')
    assert norm == "قال «أهلاً»، ثم سأل «حقاً»؟"
    assert fixes == 2

    html_line = '<font color="#fff">مرحباً</font>'
    norm_html, _ = normalize_arabic_typography(html_line)
    assert '<font color="#fff">' in norm_html


def test_stray_speaker_prefix_skips_novel_beats_and_generic_char_names() -> None:
    assert _is_stray_arabic_speaker_prefix("بياتريس: «لا تضطرّ بيتي إلى التكرار.»") is True
    assert _is_stray_arabic_speaker_prefix("سوبارو: «...بوابتي إذن.»") is True
    assert _is_stray_arabic_speaker_prefix("الرجل الملثم: «أخرس.»") is True

    # Legitimate Arabic novel attribution beats must NOT be flagged
    assert _is_stray_arabic_speaker_prefix("قالت رام: «مولاتي… إميليا…»") is False
    assert _is_stray_arabic_speaker_prefix("أجابت نادية: «وعدتُ أرملة عامل الميناء.»") is False
    assert _is_stray_arabic_speaker_prefix("تمتم وقد خفض صوته: «ما كان الأمر ليعدو تفتيشًا.»") is False
    assert _is_stray_arabic_speaker_prefix("همس: «خذيه.»") is False
    assert _is_stray_arabic_speaker_prefix("فقال أوتو: «انتظر لحظة.»") is False

    # Fan-TL threshold triggers on 2/18 lines (dev_03)
    units = ['Subaru: "A"', 'Subaru: "B"'] + [f"Narration {i}." for i in range(16)]
    assert _has_fan_tl_speaker_prefixes(units) is True

    # Generic words like "man", "white", "fox" must NOT leak generic/parenthetical characters
    chars = CharacterStore(
        characters=[
            CharacterProfile(name_en="Masked Man", name_ar="الرجل الملثم", gender="ذكر", status="approved"),
            CharacterProfile(name_en="Echidna (White Fox)", name_ar="إيكيدنا", gender="أنثى", status="approved"),
            *(
                CharacterProfile(name_en=f"ZZChar{i}", name_ar=f"شخصية{i}", gender="ذكر", status="approved")
                for i in range(20)
            ),
        ]
    )
    _, fc_none = filter_context_for_chunk("The man saw a white fox in the snow.", "", [], GlossaryStore(), chars)
    assert [c.name_en for c in fc_none.characters] == []
    _, fc_hit = filter_context_for_chunk("The masked man drew his blade.", "", [], GlossaryStore(), chars)
    assert [c.name_en for c in fc_hit.characters] == ["Masked Man"]
