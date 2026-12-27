"""Side-by-side RTL HTML diff report generator (Pass 2 Draft vs Pass 3 Final)."""

from __future__ import annotations

import difflib
import html
import json
from pathlib import Path

from shaula.models import QAReport
from shaula.pipeline.engine import TranslationPipeline, split_paragraphs


def _inline_word_diff(old_text: str, new_text: str) -> tuple[str, str]:
    """Return (old_html, new_html) with word-level <del>/<ins> highlights."""
    old_words = old_text.split()
    new_words = new_text.split()
    sm = difflib.SequenceMatcher(a=old_words, b=new_words, autojunk=False)
    old_out: list[str] = []
    new_out: list[str] = []

    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            seg = html.escape(" ".join(old_words[i1:i2]))
            old_out.append(seg)
            new_out.append(seg)
        elif op == "delete":
            old_out.append(f"<del>{html.escape(' '.join(old_words[i1:i2]))}</del>")
        elif op == "insert":
            new_out.append(f"<ins>{html.escape(' '.join(new_words[j1:j2]))}</ins>")
        elif op == "replace":
            old_out.append(f"<del>{html.escape(' '.join(old_words[i1:i2]))}</del>")
            new_out.append(f"<ins>{html.escape(' '.join(new_words[j1:j2]))}</ins>")

    return " ".join(old_out), " ".join(new_out)


def generate_diff_html(
    pipeline: TranslationPipeline,
    chapter_id: str,
    output_path: Path | None = None,
) -> Path:
    """Build a dark-theme RTL HTML diff report comparing draft.md against final.md."""
    cdir = pipeline.chapter_dir(chapter_id)
    draft_path = cdir / "draft.md"
    final_path = cdir / "final.md"
    qa_path = cdir / "qa_report.json"

    if not draft_path.exists() or not final_path.exists():
        raise FileNotFoundError(
            f"Missing draft.md or final.md for chapter {chapter_id!r} in {cdir}"
        )

    draft_paras = split_paragraphs(draft_path.read_text(encoding="utf-8"))
    final_paras = split_paragraphs(final_path.read_text(encoding="utf-8"))

    report: QAReport | None = None
    if qa_path.exists():
        report = QAReport.model_validate(json.loads(qa_path.read_text(encoding="utf-8")))

    max_len = max(len(draft_paras), len(final_paras))
    rows_html: list[str] = []
    changed_count = 0
    for idx in range(max_len):
        old_p = draft_paras[idx] if idx < len(draft_paras) else ""
        new_p = final_paras[idx] if idx < len(final_paras) else ""
        if old_p == new_p:
            row_cls = "row-same"
            old_cell = html.escape(old_p)
            new_cell = html.escape(new_p)
        else:
            changed_count += 1
            row_cls = "row-changed"
            old_cell, new_cell = _inline_word_diff(old_p, new_p)
        rows_html.append(
            f'<tr class="{row_cls}">'
            f'<td class="col-idx">{idx + 1}</td>'
            f'<td class="col-draft">{old_cell}</td>'
            f'<td class="col-final">{new_cell}</td>'
            f"</tr>"
        )

    score_before = str(report.lint_before.score) if report else "—"
    score_after = str(report.lint_after.score) if report else "—"
    mqm_html = ""
    if report and report.mqm_scores:
        cards = "".join(
            f'<div class="metric"><span class="label">{html.escape(k)}</span>'
            f'<span class="value">{v}</span></div>'
            for k, v in report.mqm_scores.items()
        )
        mqm_html = f'<section class="mqm-strip">{cards}</section>'

    edits_html = ""
    if report and report.edits_made:
        items = "".join(
            f"<li><strong>{html.escape(e.category)}:</strong> "
            f"{html.escape(e.issue)} ← <em>{html.escape(e.fix)}</em></li>"
            for e in report.edits_made
        )
        edits_html = f'<section class="panel"><h2>ملخص التعديلات ({len(report.edits_made)})</h2><ul>{items}</ul></section>'

    queue_html = ""
    if report and report.review_queue:
        items = "".join(f"<li>{html.escape(q)}</li>" for q in report.review_queue)
        queue_html = f'<section class="panel panel-warn"><h2>قائمة المراجعة البشرية ({len(report.review_queue)})</h2><ul>{items}</ul></section>'

    out = output_path or (cdir / "diff_report.html")
    doc = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>مقارنة المراجعة — {html.escape(chapter_id)}</title>
  <style>
    :root {{
      color-scheme: dark;
      --bg: #08090a;
      --surface: #0f1011;
      --surface-elevated: #161719;
      --text: #f7f8f8;
      --muted: #9297a1;
      --border: rgba(255,255,255,0.09);
      --accent: #5e6ad2;
      --success: #4cb782;
      --warning: #d7a642;
      --danger: #eb5757;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 24px;
      background: var(--bg);
      color: var(--text);
      font-family: "IBM Plex Sans Arabic", "Amiri", "Segoe UI", sans-serif;
      font-size: 14px;
      line-height: 1.75;
    }}
    main {{ max-width: 1200px; margin: 0 auto; }}
    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: baseline;
      gap: 12px;
      border-bottom: 1px solid var(--border);
      padding-bottom: 16px;
      margin-bottom: 16px;
    }}
    h1 {{ font-size: 1.5rem; margin: 0; font-weight: 600; }}
    h2 {{ font-size: 1rem; margin: 0 0 12px 0; font-weight: 600; }}
    .meta {{ color: var(--muted); font-variant-numeric: tabular-nums; }}
    .metrics, .mqm-strip {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      margin-bottom: 16px;
    }}
    .metric {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 12px 16px;
      min-width: 128px;
    }}
    .metric .label {{ display: block; color: var(--muted); font-size: 12px; }}
    .metric .value {{ display: block; font-size: 1.25rem; font-weight: 600; font-variant-numeric: tabular-nums; }}
    .metric .value.ok {{ color: var(--success); }}
    .panel {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 16px 20px;
      margin-bottom: 16px;
    }}
    .panel-warn {{ border-color: rgba(215, 166, 66, 0.45); }}
    .panel ul {{ margin: 0; padding-right: 20px; }}
    table {{
      width: 100%;
      border-collapse: collapse;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      overflow: hidden;
    }}
    th, td {{
      border-bottom: 1px solid var(--border);
      padding: 12px 16px;
      vertical-align: top;
      text-align: right;
    }}
    th {{
      background: var(--surface-elevated);
      color: var(--muted);
      font-weight: 500;
      font-size: 12px;
    }}
    .col-idx {{ width: 48px; color: var(--muted); font-variant-numeric: tabular-nums; }}
    .col-draft, .col-final {{ width: 47%; }}
    .row-changed {{ background: rgba(94, 106, 210, 0.06); }}
    del {{
      background: rgba(235, 87, 87, 0.22);
      color: #ffb4b4;
      text-decoration: line-through;
      padding: 0 3px;
      border-radius: 4px;
    }}
    ins {{
      background: rgba(76, 183, 130, 0.22);
      color: #a9f0cb;
      text-decoration: none;
      padding: 0 3px;
      border-radius: 4px;
    }}
  </style>
</head>
<body>
  <main>
    <header>
      <h1>تقرير مقارنة المراجعة: {html.escape(chapter_id)}</h1>
      <span class="meta">الفقرات المعدّلة: {changed_count} / {max_len}</span>
    </header>
    <section class="metrics">
      <div class="metric"><span class="label">الدرجة قبل المراجعة</span><span class="value">{score_before}</span></div>
      <div class="metric"><span class="label">الدرجة بعد المراجعة</span><span class="value ok">{score_after}</span></div>
      <div class="metric"><span class="label">تعديلات المحرّر</span><span class="value">{len(report.edits_made) if report else 0}</span></div>
      <div class="metric"><span class="label">عناصر المراجعة</span><span class="value">{len(report.review_queue) if report else 0}</span></div>
    </section>
    {mqm_html}
    {edits_html}
    {queue_html}
    <table>
      <thead>
        <tr><th>#</th><th>المسودة (Pass 2)</th><th>النهائي المنقّح (Pass 3)</th></tr>
      </thead>
      <tbody>
        {"".join(rows_html)}
      </tbody>
    </table>
  </main>
</body>
</html>
"""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, encoding="utf-8")
    return out
