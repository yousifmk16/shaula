"""Tests for the minimal AMS-inspired Shoula skill harness (`prepare` → `check` → `finish`)."""

import json
from pathlib import Path

from typer.testing import CliRunner

from shoula.cli import app
from shoula.models import CharacterProfile, GlossaryEntry, ProjectConfig
from shoula.pipeline.engine import TranslationPipeline
from shoula.skill_harness import (
    check_skill_workspace,
    finish_skill_workspace,
    prepare_skill_workspace,
    row_hash,
)

runner = CliRunner()


def _setup_project(tmp_path: Path) -> TranslationPipeline:
    pipe = TranslationPipeline("sk-demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="sk-demo", title="Skill Demo"))
    g = pipe.load_glossary()
    g.entries.append(GlossaryEntry(en="Watchtower", jp="監視塔", ar="برج المراقبة"))
    pipe.save_glossary(g)
    c = pipe.load_characters()
    c.characters.append(CharacterProfile(name_en="Rem", name_ar="ريم", gender="أنثى"))
    pipe.save_characters(c)
    cdir = pipe.chapter_dir("ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "source_en.txt").write_text(
        "Rem looked up at the Watchtower.\n\nShe stayed silent.\n\nThe wind blew softly.",
        encoding="utf-8",
    )
    return pipe


def test_prepare_check_patch_keep_and_finish(tmp_path: Path) -> None:
    pipe = _setup_project(tmp_path)
    work = tmp_path / "work"
    summary = prepare_skill_workspace(pipe, "ch01", work)
    assert summary["total_paragraphs"] == 3
    assert summary["glossary_count"] == 1
    assert summary["character_count"] == 1
    assert "P001 | Rem looked up" in (work / "input.txt").read_text(encoding="utf-8")

    # Write batch with 1 gender error, 1 unbalanced quote, and 1 clean line
    (work / "batch_001.txt").write_text(
        "P001 | قال ريم وهي تنظر إلى برج المراقبة.\nP002 | «بقيت صامتة.\nP003 | هبّت الريحُ برفق.\n",
        encoding="utf-8",
    )
    chk = check_skill_workspace(pipe, work)
    assert chk["ok"] is False
    codes = {f["code"] for f in chk["flags"]}
    assert "gender-mismatch" in codes
    assert "unbalanced-quotes" in codes

    # Patch P001 surgically, keep P002 via exact ID@hash token
    patch_file = work / "fixes.ndjson"
    patch_file.write_text(
        json.dumps(["P001", "قالت ريم وهي تنظر إلى برج المراقبة."], ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    keep_tok = f"P002@{row_hash('«بقيت صامتة.')}"
    out_md = tmp_path / "out.md"
    fin = finish_skill_workspace(
        pipe, work, out_md, patch_path=patch_file, keep_tokens=(keep_tok,)
    )
    assert fin["ok"] is True
    assert fin["written"] is True
    assert fin["patched"] == 1
    final_txt = out_md.read_text(encoding="utf-8")
    assert "قالت ريم وهي تنظر إلى برج المراقبة." in final_txt
    assert "هبّت الريحُ برفق." in final_txt


def test_skill_cli_roundtrip(tmp_path: Path) -> None:
    _setup_project(tmp_path)
    work = tmp_path / "cli_work"
    r1 = runner.invoke(
        app,
        [
            "skill",
            "prepare",
            "sk-demo",
            "-c",
            "ch01",
            "--workdir",
            str(work),
            "--max-paragraphs",
            "2",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r1.exit_code == 0, r1.output

    (work / "batch_001.txt").write_text(
        "P001 | نظرت ريم إلى برج المراقبة.\nP002 | بقيت صامتة.\n",
        encoding="utf-8",
    )
    out_md = tmp_path / "cli_out.md"
    r2 = runner.invoke(
        app,
        [
            "skill",
            "finish",
            "sk-demo",
            "--workdir",
            str(work),
            "--out",
            str(out_md),
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r2.exit_code == 0, r2.output
    assert out_md.exists()


def test_strict_style_guards_flag_calques_and_slang(tmp_path: Path) -> None:
    pipe = _setup_project(tmp_path)
    work = tmp_path / "strict_work"
    prepare_skill_workspace(pipe, "ch01", work)
    (work / "batch_001.txt").write_text(
        "P001 | أُسقطت القلعة من قِبل العدو في برج المراقبة.\n"
        "P002 | فقالت: «خلّونا نرتّب الأمور».\n"
        "P003 | هبّت الريحُ العليلة في صمت.\n",
        encoding="utf-8",
    )
    chk_off = check_skill_workspace(pipe, work, strict_style_guards=False)
    assert chk_off["ok"] is True

    chk_on = check_skill_workspace(pipe, work, strict_style_guards=True)
    assert chk_on["ok"] is False
    codes = {(f["id"], f["code"]) for f in chk_on["flags"]}
    assert ("P001", "aranjiyyah-high") in codes
    assert ("P002", "colloquial-slang") in codes
    assert not any(f["id"] == "P003" for f in chk_on["flags"])


def test_prepare_with_brief_and_address_map(tmp_path: Path) -> None:
    from shoula.models import LLMResponse

    class _FakeBrief:
        def complete(self, *args, **kwargs) -> LLMResponse:
            return LLMResponse(content="- Keep Rem feminine.\n- Avoid English calques.", provider="m", model="m")

    pipe = _setup_project(tmp_path)
    chars = pipe.load_characters()
    chars.characters[0].address_map = {"Subaru": "سوبارو-كن"}
    pipe.save_characters(chars)
    work = tmp_path / "brief_work"
    prepare_skill_workspace(pipe, "ch01", work, brief_provider=_FakeBrief())
    assert (work / "brief.md").exists()
    ctx = (work / "context.md").read_text(encoding="utf-8")
    assert "Address map: Subaru: سوبارو-كن" in ctx
    assert "## Pre-Translation Literary Brief" in ctx


def test_critic_flag_paragraphs_caps_and_filters(tmp_path: Path) -> None:
    from shoula.models import LLMResponse
    from shoula.skill_harness import critic_flag_paragraphs

    class _FakeCritic:
        def complete(self, *args, **kwargs) -> LLMResponse:
            payload = {
                "flags": [
                    {"id": "P001", "code": "critic-major", "detail": "d1"},
                    {"id": "P999", "code": "critic-major", "detail": "invalid"},
                    {"id": "P002", "code": "critic-major", "detail": "d2"},
                    {"id": "P003", "code": "critic-major", "detail": "d3"},
                    {"id": "P004", "code": "critic-major", "detail": "d4"},
                    {"id": "P005", "code": "critic-major", "detail": "d5"},
                ]
            }
            return LLMResponse(content=json.dumps(payload), provider="m", model="m")

    rows = {f"P{i:03d}": f"نص {i}" for i in range(1, 6)}
    flags = critic_flag_paragraphs("src", rows, "ctx", _FakeCritic(), max_flags=4)
    assert [f["id"] for f in flags] == ["P001", "P002", "P003", "P004"]


def test_run_skill_chapter_batched_and_resumable(tmp_path: Path) -> None:
    import re

    from shoula.models import LLMResponse
    from shoula.skill_harness import run_skill_chapter

    calls: list[str] = []

    class _FakeBrief:
        def complete(self, *args, **kwargs) -> LLMResponse:
            return LLMResponse(content="- Keep names consistent.", provider="m", model="m")

    class _FakeWriter:
        def complete(self, messages, **kwargs) -> LLMResponse:
            user_txt = messages[-1].content
            calls.append(user_txt)
            ids = re.findall(r"^(P\d{3})\s*\|", user_txt, flags=re.MULTILINE)
            out_lines = [f"{pid} | ترجمة عربية نظيفة للفقرة رقم {pid[1:]}." for pid in ids]
            return LLMResponse(content="\n".join(out_lines), provider="m", model="m")

    pipe = _setup_project(tmp_path)
    cdir = pipe.chapter_dir("ch05")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "source_en.txt").write_text(
        "\n\n".join(f"Paragraph {i} text here." for i in range(1, 6)),
        encoding="utf-8",
    )
    work = tmp_path / "run_work"
    out_md = tmp_path / "chapter_out.md"
    res = run_skill_chapter(
        pipe,
        "ch05",
        work,
        out_md,
        writer_provider=_FakeWriter(),
        brief_provider=_FakeBrief(),
        batch_size=2,
    )
    assert res["batches"] == 3
    assert res["total_translated"] == 5
    assert res["remaining_flags"] == 0
    assert (work / "brief_001.md").exists()
    assert (work / "brief_002.md").exists()
    assert (work / "brief_003.md").exists()
    assert "<previous_tail_do_not_translate>" in calls[1]
    assert out_md.exists()

    # Re-running with all batches complete must skip writer calls (resumable!)
    calls.clear()
    res2 = run_skill_chapter(
        pipe,
        "ch05",
        work,
        out_md,
        writer_provider=_FakeWriter(),
        brief_provider=_FakeBrief(),
        batch_size=2,
    )
    assert res2["total_translated"] == 5
    assert calls == []


def test_style_policy_lines_novel_vs_vn_script(tmp_path: Path) -> None:
    pipe = _setup_project(tmp_path)
    cdir = pipe.chapter_dir("fan01")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "source_en.txt").write_text(
        'Otto: "Hello there."\n\nSubaru: "Hey, Otto."\n\nHe sat down.',
        encoding="utf-8",
    )
    work = tmp_path / "fan_work"
    prepare_skill_workspace(pipe, "fan01", work)
    ctx = (work / "context.md").read_text(encoding="utf-8")
    assert "Honorifics (localize)" in ctx
    assert "Novel dialogue style" in ctx

    cdir_vn = pipe.chapter_dir("vn02")
    cdir_vn.mkdir(parents=True, exist_ok=True)
    (cdir_vn / "source_en.txt").write_text(
        "[ARIA] Hi {player_name}!\n[KAEL] Wait %d sec.",
        encoding="utf-8",
    )
    work_vn = tmp_path / "vn_work"
    prepare_skill_workspace(pipe, "vn02", work_vn)
    ctx_vn = (work_vn / "context.md").read_text(encoding="utf-8")
    assert "Novel dialogue style" not in ctx_vn


def test_cross_batch_terms_and_high_calque_patch(tmp_path: Path) -> None:
    import re

    from shoula.models import LLMResponse
    from shoula.skill_harness import run_skill_chapter

    system_prompts: list[str] = []

    class _FakeBriefAndTerms:
        def complete(self, messages, json_mode=False, **kwargs) -> LLMResponse:
            if json_mode:
                return LLMResponse(
                    content='{"terms": {"Frufoo": "فروفو", "Sword Wolf": "الذئب السيف"}}',
                    provider="m",
                    model="m",
                )
            return LLMResponse(content="- Keep tone crisp.", provider="m", model="m")

    class _FakeWriter:
        def complete(self, messages, **kwargs) -> LLMResponse:
            user_txt = messages[-1].content
            if "Fix ONLY these flagged paragraph IDs" in user_txt:
                return LLMResponse(
                    content='["P001", "شعر بالحزن وهو ينظر إلى فروفو."]',
                    provider="m",
                    model="m",
                )
            system_prompts.append(messages[0].content)
            ids = re.findall(r"^(P\d{3})\s*\|", user_txt, flags=re.MULTILINE)
            out_lines = []
            for pid in ids:
                if pid == "P001":
                    out_lines.append(f"{pid} | هذا الأمر جعلني أشعر بالحزن.")
                else:
                    out_lines.append(f"{pid} | سار فروفو بهدوء.")
            return LLMResponse(content="\n".join(out_lines), provider="m", model="m")

    pipe = _setup_project(tmp_path)
    cdir = pipe.chapter_dir("ch06t")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "source_en.txt").write_text(
        "\n\n".join(f"Paragraph {i} with Frufoo." for i in range(1, 5)),
        encoding="utf-8",
    )
    work = tmp_path / "terms_work"
    out_md = tmp_path / "ch06t.md"
    res = run_skill_chapter(
        pipe,
        "ch06t",
        work,
        out_md,
        writer_provider=_FakeWriter(),
        brief_provider=_FakeBriefAndTerms(),
        batch_size=2,
    )
    assert res["patched"] == 1
    assert (work / "running_terms.json").exists()
    assert "Frufoo → **فروفو**" in system_prompts[1]
    assert "جعلني أشعر" not in out_md.read_text(encoding="utf-8")
