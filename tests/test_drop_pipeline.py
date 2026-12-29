"""Tests for the automated dual-model drop-in pipeline (`drop`, `watch`, `dropzone`)."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from unittest.mock import patch

import httpx
from typer.testing import CliRunner

from shoula.cli import app
from shoula.drop import (
    auto_detect_project,
    default_output_path,
    translate_file,
    watch_drop_folder,
)
from shoula.io.dropzone import create_dropzone_server, get_dropzone_html
from shoula.llm.base import ClaudeQuotaLimitError
from shoula.models import ProjectConfig
from shoula.pipeline.engine import TranslationPipeline

runner = CliRunner()


def _seed_rezero_project(projects_dir: Path) -> None:
    pipe = TranslationPipeline("rezero-arc7", projects_dir=projects_dir)
    pipe.save_config(ProjectConfig(slug="rezero-arc7", title="Re:Zero Arc 7"))


def test_auto_detect_project_and_output_paths(tmp_path: Path) -> None:
    _seed_rezero_project(tmp_path)
    assert auto_detect_project("Subaru looked at Rem in Vollachia.", tmp_path) == "rezero-arc7"
    assert auto_detect_project("Inspector Nadia unlocked the warehouse.", tmp_path) is None

    assert default_output_path(Path("ep01.srt")).name == "ep01.ar.srt"
    assert default_output_path(Path("book.pdf")).name == "book.ar.md"
    assert default_output_path(Path("scene.ass"), Path("out")).as_posix() == "out/scene.ar.ass"


def test_translate_file_mock_srt_and_rezero_auto_attach(tmp_path: Path) -> None:
    _seed_rezero_project(tmp_path)
    srt_in = tmp_path / "clip.srt"
    srt_in.write_text(
        "1\n00:00:01,000 --> 00:00:03,000\n<i>Hello world.</i>\n\n"
        "2\n00:00:04,000 --> 00:00:06,000\n- Let's go.\n",
        encoding="utf-8",
    )
    res_srt = translate_file(
        srt_in,
        projects_dir=tmp_path,
        provider_override="mock",
    )
    assert res_srt.script_format == "srt"
    assert res_srt.attached_project is None
    assert Path(res_srt.output_path).name == "clip.ar.srt"
    assert Path(res_srt.output_path).exists()
    assert Path(res_srt.audit_path).exists()
    assert "00:00:01,000 --> 00:00:03,000" in Path(res_srt.output_path).read_text(encoding="utf-8")

    rz_in = tmp_path / "rz.txt"
    rz_in.write_text("Subaru called Rem softly in the Vollachia forest.", encoding="utf-8")
    res_rz = translate_file(rz_in, projects_dir=tmp_path, provider_override="mock")
    assert res_rz.attached_project == "rezero-arc7"
    assert res_rz.script_format == "novel"


def test_watch_drop_folder_once_and_quota_pause(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    outbox = tmp_path / "outbox"
    done = tmp_path / "done"
    failed = tmp_path / "failed"
    inbox.mkdir()
    src = inbox / "note.txt"
    src.write_text("A quiet morning by the sea.", encoding="utf-8")

    events = watch_drop_folder(
        inbox, outbox, done, failed, once=True, provider_override="mock", projects_dir=tmp_path
    )
    assert len(events) == 1
    assert events[0]["status"] == "ok"
    assert (outbox / "note.ar.txt").exists()
    assert (done / "note.txt").exists()

    # Quota limit leaves file untouched in inbox/
    src2 = inbox / "paused.txt"
    src2.write_text("Second note waiting for reset.", encoding="utf-8")
    with patch("shoula.drop.translate_file", side_effect=ClaudeQuotaLimitError(0.95, 1798333800)):
        ev2 = watch_drop_folder(
            inbox, outbox, done, failed, once=True, provider_override="mock", projects_dir=tmp_path
        )
    assert ev2[0]["status"] == "quota_paused"
    assert src2.exists()
    assert not (failed / "paused.txt").exists()


def test_drop_cli_command(tmp_path: Path) -> None:
    src = tmp_path / "cli_sample.txt"
    src.write_text("The lantern flickered in the dark room.", encoding="utf-8")
    r = runner.invoke(
        app,
        [
            "drop",
            str(src),
            "--provider-override",
            "mock",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r.exit_code == 0, r.output
    assert (tmp_path / "cli_sample.ar.txt").exists()


def test_dropzone_linear_precision_tokens_and_http_api(tmp_path: Path) -> None:
    html = get_dropzone_html()
    for token in ("#08090a", "#0f1011", "#5e6ad2", "tabular-nums", "prefers-reduced-motion"):
        assert token in html
    assert "linear-gradient" not in html
    assert "backdrop-filter" not in html

    srv = create_dropzone_server(
        host="127.0.0.1",
        port=0,
        output_dir=tmp_path / "outbox",
        provider_override="mock",
    )
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        st = httpx.get(f"{base}/api/status", timeout=5)
        assert st.status_code == 200
        assert st.json()["ok"] is True

        post = httpx.post(
            f"{base}/api/jobs",
            json={"filename": "ui.txt", "text": "Testing async dropzone.", "format": "auto"},
            timeout=5,
        )
        assert post.status_code == 202
        jid = post.json()["job_id"]

        data: dict = {}
        for _ in range(40):
            gr = httpx.get(f"{base}/api/jobs/{jid}", timeout=5)
            data = gr.json()
            if data["status"] == "done":
                break
            time.sleep(0.05)
        assert data["status"] == "done"
        assert data["result"]["script_format"] == "novel"

        dl = httpx.get(f"{base}/api/jobs/{jid}/download", timeout=5)
        assert dl.status_code == 200
        assert "attachment;" in dl.headers.get("Content-Disposition", "")
    finally:
        srv.shutdown()
        srv.server_close()


def test_auditor_ignores_srt_timestamps_and_html_tags() -> None:
    from shoula.style.auditor import audit_translation_text

    en_srt = (
        "1\n00:00:01,500 --> 00:00:04,200\n<i>This was supposed to be an easy escort mission.</i>\n\n"
        "2\n00:00:04,500 --> 00:00:07,100\n- Keep your head down, rookie.\n- Easier said than done!\n\n"
        "3\n00:00:07,600 --> 00:00:10,800\nBy the way, where did the captain go?\n\n"
        "4\n00:00:11,200 --> 00:00:14,000\n<i>Hold on footsteps on the roof now.</i>\n\n"
        "5\n00:00:14,400 --> 00:00:17,200\nDo not breathe a word until I give the signal to move.\n\n"
        "6\n00:00:17,800 --> 00:00:20,500\nUnderstood. Let us move right now before they spot us!\n"
    )
    ar_srt = (
        "1\n00:00:01,500 --> 00:00:04,200\n<i>حسبناها مهمة مرافقة يسيرة للغاية.</i>\n\n"
        "2\n00:00:04,500 --> 00:00:07,100\n- اخفض رأسك أيها المستجد الآن.\n- ما أسهل الكلام عند الخطر!\n\n"
        "3\n00:00:07,600 --> 00:00:10,800\nبالمناسبة إلى أين مضى القائد اليوم؟\n\n"
        "4\n00:00:11,200 --> 00:00:14,000\n<i>تمهّل وقع أقدام فوق السطح الآن.</i>\n\n"
        "5\n00:00:14,400 --> 00:00:17,200\nلا تنطق بحرف واحد حتى أعطيك إشارة التحرك.\n\n"
        "6\n00:00:17,800 --> 00:00:20,500\nمفهوم هيا نتحرك بسرعة قبل أن يلمحونا!\n"
    )
    rep = audit_translation_text("sample.srt", ar_srt, source_en=en_srt)
    assert rep.latin_leaks == []
    assert rep.ar_en_ratio is not None and rep.ar_en_ratio >= 0.55
    assert rep.score >= 95
