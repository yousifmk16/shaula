"""Phase 2 tests: Adaptive Memory, Balāgha Copilot, `.docx`/`.xliff` round-trip, and RTL Studio."""

from __future__ import annotations

import json
import threading
import urllib.request
import zipfile
from pathlib import Path

from shoula.engines.adaptive_memory import (
    add_glossary_term_interactive,
    record_human_edit,
)
from shoula.engines.copilot import suggest_balagha_rewrites
from shoula.io.roundtrip import (
    create_minimal_docx,
    export_xliff,
    import_xliff,
    parse_docx_units,
    reassemble_docx,
)
from shoula.io.studio import create_studio_server
from shoula.models import LLMResponse
from shoula.pipeline.engine import TranslationPipeline


class _JsonRewriteProvider:
    provider_name = "mock"
    model = "mock-copilot"

    def complete(self, *_: object, **__: object) -> LLMResponse:
        payload = {
            "crisp": "أفاق سوبارو فجأة على صراخٍ مكتوم.",
            "elevated": "هبّ سوبارو من إغفاءته على وقع صرخةٍ مخنوقة.",
            "faithful": "استيقظ سوبارو بغتةً على صراخٍ مكتوم.",
            "notes": "أُزيل الحرف الزائد وتُركت الجملة فعلية رشيقة.",
        }
        return LLMResponse(
            content=json.dumps(payload, ensure_ascii=False),
            provider="mock",
            model="mock-copilot",
        )


def test_adaptive_memory_edit_and_glossary(tmp_path: Path) -> None:
    proj = tmp_path / "demo"
    res = record_human_edit(
        proj,
        "قام سوبارو بفتح الباب الحديدي القديم",
        "فتح سوبارو الباب الحديدي القديم",
        en_context="Subaru opened the old iron door slowly.",
    )
    assert res["traps_added"] >= 1
    assert res["exemplars_added"] == 1
    assert (proj / "error_traps.yaml").exists()
    assert (proj / "style_memory.yaml").exists()

    gl_add = add_glossary_term_interactive(
        proj, "Witch's Miasma", "أبخرة الساحرة", jp_term="魔女の瘴気", category="term"
    )
    assert gl_add["action"] == "added"
    assert gl_add["total_terms"] == 1

    gl_upd = add_glossary_term_interactive(proj, "Witch's Miasma", "أبخرة الساحرة الكثيفة")
    assert gl_upd["action"] == "updated"
    assert gl_upd["total_terms"] == 1


def test_copilot_offline_and_mock_provider() -> None:
    offline = suggest_balagha_rewrites("ليس هذا صحيحًا قطّ، وقام بفتح الباب.")
    assert offline["provider_used"] is None
    assert len(offline["morpho_findings"]) >= 1
    assert offline["aranjiyyah_score"] <= 100

    with_llm = suggest_balagha_rewrites(
        "قام سوبارو بالاستيقاظ.",
        en_source="Subaru woke up suddenly to a muffled scream.",
        provider=_JsonRewriteProvider(),  # type: ignore[arg-type]
    )
    assert with_llm["provider_used"] == "mock:mock-copilot"
    assert with_llm["suggestions"]["crisp"].startswith("أفاق")
    assert with_llm["suggestions"]["elevated"]


def test_docx_rtl_and_xliff_roundtrip(tmp_path: Path) -> None:
    src_docx = tmp_path / "in.docx"
    out_docx = tmp_path / "out.ar.docx"
    create_minimal_docx(["First paragraph.", "Second paragraph."], src_docx)
    units = parse_docx_units(src_docx)
    assert units == ["First paragraph.", "Second paragraph."]

    ar_paras = ["الفقرة الأولى.", "الفقرة الثانية."]
    reassemble_docx(src_docx, ar_paras, out_docx)
    assert parse_docx_units(out_docx) == ar_paras

    with zipfile.ZipFile(out_docx, "r") as zf:
        xml_text = zf.read("word/document.xml").decode("utf-8")
    assert "bidi" in xml_text
    assert "rtl" in xml_text

    xliff_path = tmp_path / "chapter.xliff"
    export_xliff(
        [
            {"id": "P001", "source": "Hello world.", "target": "مرحبًا بالعالم."},
            {"id": "P002", "source": "Good night.", "target": "تصبح على خير."},
        ],
        xliff_path,
    )
    parsed = import_xliff(xliff_path)
    assert len(parsed) == 2
    assert parsed[0]["id"] == "P001"
    assert parsed[1]["target"] == "تصبح على خير."


def test_studio_http_endpoints(tmp_path: Path) -> None:
    pipe = TranslationPipeline("test-proj", projects_dir=tmp_path)
    cdir = pipe.chapter_dir("ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "source_en.txt").write_text("Subaru opened the door.\n\nHe stepped inside.", encoding="utf-8")
    (cdir / "source_jp.txt").write_text("スバルは扉を開けた。\n\n中へ足を踏み入れた。", encoding="utf-8")
    (cdir / "final.md").write_text("قام سوبارو بفتح الباب.\n\nخطا إلى الداخل.", encoding="utf-8")

    srv = create_studio_server("test-proj", "ch01", host="127.0.0.1", port=0, projects_dir=tmp_path)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        html = urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode("utf-8")
        assert "Shoula Studio" in html
        assert "#08090a" in html

        ch = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/chapter").read().decode("utf-8"))
        assert len(ch["rows"]) == 2
        assert ch["rows"][0]["id"] == "P001"

        def _post(path: str, payload: dict[str, object]) -> dict[str, object]:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            return json.loads(urllib.request.urlopen(req).read().decode("utf-8"))

        lint_out = _post("/api/lint", {"ar": "ليس صحيحًا قطّ."})
        assert len(lint_out["morpho_findings"]) >= 1  # type: ignore[arg-type]

        save_out = _post(
            "/api/save",
            {
                "id": "P001",
                "before_ar": "قام سوبارو بفتح الباب.",
                "after_ar": "فتح سوبارو الباب.",
                "en_context": "Subaru opened the door.",
            },
        )
        assert save_out["saved"] is True
        assert "فتح سوبارو الباب." in (cdir / "final.md").read_text(encoding="utf-8")

        gl_out = _post("/api/glossary", {"en": "Lugunica", "ar": "لوغونيكا"})
        assert gl_out["action"] == "added"

        rw_out = _post("/api/rewrite", {"ar": "قام سوبارو بفتح الباب.", "en_source": "Subaru opened the door."})
        assert "aranjiyyah_score" in rw_out
    finally:
        srv.shutdown()
        srv.server_close()
