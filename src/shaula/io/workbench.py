"""Zero-dependency Linear Precision RTL HTML interactive workbench for Shaula projects."""

from __future__ import annotations

import functools
import html
import http.server
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from shaula.llm.providers import load_claude_quota
from shaula.pipeline.engine import TranslationPipeline, split_paragraphs
from shaula.pipeline.usage import summarize_usage
from shaula.style.auditor import audit_chapter
from shaula.style.linter import lint_arabic_text


def build_workbench_payload(pipeline: TranslationPipeline) -> dict[str, Any]:
    """Assemble project metadata, chapters, audits, glossary, characters, usage, and quota."""
    config = pipeline.load_config()
    glossary = pipeline.load_glossary()
    characters = pipeline.load_characters()
    usage = summarize_usage(pipeline.usage_log_path)

    quota_info: dict[str, Any] = {}
    try:
        q = load_claude_quota() or {}
        five_h = q.get("five_hour") or {}
        seven_d = q.get("seven_day") or {}
        util = five_h.get("utilization")
        quota_info = {
            "blocked": bool(util is not None and float(util) >= 95.0),
            "utilization": util,
            "resets_at": five_h.get("resetsAt"),
            "seven_day_utilization": seven_d.get("utilization"),
        }
    except Exception:
        quota_info = {"blocked": False, "utilization": None, "resets_at": None}

    chapters_out: list[dict[str, Any]] = []
    for cid in pipeline.list_chapters():
        cdir = pipeline.chapter_dir(cid)
        target = cdir / "final.md"
        if not target.exists():
            target = cdir / "draft.md"
        if not target.exists():
            continue

        ar_text = target.read_text(encoding="utf-8")
        en_text = (
            (cdir / "source_en.txt").read_text(encoding="utf-8")
            if (cdir / "source_en.txt").exists()
            else ""
        )
        jp_text = (
            (cdir / "source_jp.txt").read_text(encoding="utf-8")
            if (cdir / "source_jp.txt").exists()
            else ""
        )
        audit = audit_chapter(pipeline, cid)
        lint = lint_arabic_text(ar_text)

        title_ar = ""
        analysis_path = cdir / "analysis.json"
        if analysis_path.exists():
            try:
                data = json.loads(analysis_path.read_text(encoding="utf-8"))
                title_ar = str(data.get("chapter_title_ar", "")).strip()
            except Exception:
                title_ar = ""

        chapters_out.append(
            {
                "id": cid,
                "title_ar": title_ar,
                "audit": asdict(audit),
                "ar_paragraphs": split_paragraphs(ar_text),
                "en_paragraphs": split_paragraphs(en_text) if en_text.strip() else [],
                "jp_paragraphs": split_paragraphs(jp_text) if jp_text.strip() else [],
                "findings": [f.model_dump() for f in lint.findings[:30]],
            }
        )

    total_ar_words = sum(c["audit"]["ar_words"] for c in chapters_out)
    avg_score = (
        round(sum(c["audit"]["score"] for c in chapters_out) / len(chapters_out), 1)
        if chapters_out
        else 0.0
    )

    return {
        "project": {
            "slug": config.slug,
            "title": config.title,
            "title_ar": config.title_ar,
            "tone": config.tone,
            "honorifics_policy": config.honorifics_policy,
            "analyzer": f"{config.stages.analyzer.provider}:{config.stages.analyzer.model}",
            "writer": f"{config.stages.writer.provider}:{config.stages.writer.model}",
            "editor": f"{config.stages.editor.provider}:{config.stages.editor.model}",
        },
        "summary": {
            "chapter_count": len(chapters_out),
            "total_ar_words": total_ar_words,
            "avg_audit_score": avg_score,
            "cost_usd": usage["cost_usd"],
            "total_calls": usage["total_calls"],
            "cache_hits": usage["cache_hits"],
        },
        "quota": quota_info,
        "glossary": [e.model_dump() for e in glossary.entries],
        "characters": [c.model_dump() for c in characters.characters],
        "chapters": chapters_out,
    }


def _render_workbench_html(payload: dict[str, Any]) -> str:
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    title_raw = payload["project"]["title_ar"] or payload["project"]["title"] or payload["project"]["slug"]
    page_title = html.escape(f"Shaula Workbench — {title_raw}")

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{page_title}</title>
<style>
  :root {{
    color-scheme: dark;
    --bg: #08090a;
    --surface: #0f1011;
    --surface-elevated: #161719;
    --interactive: #1c1e22;
    --text: #f7f8f8;
    --text-muted: #9297a1;
    --border: rgba(255, 255, 255, 0.09);
    --accent: #5e6ad2;
    --accent-text: #ffffff;
    --focus: #5e6ad2;
    --success: #4cb782;
    --warning: #d7a642;
    --danger: #eb5757;
    --info: #70a5eb;
    --font-ui: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-ar: "Amiri", "Noto Naskh Arabic", "Traditional Arabic", serif;
    --font-mono: "Berkeley Mono", SFMono-Regular, Consolas, monospace;
  }}
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    background: var(--bg);
    color: var(--text);
    font-family: var(--font-ui);
    font-size: 14px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }}
  .tabular {{ font-variant-numeric: tabular-nums; font-family: var(--font-mono); }}
  :focus-visible {{
    outline: 2px solid var(--focus);
    outline-offset: 2px;
  }}
  @media (prefers-reduced-motion: reduce) {{
    *, *::before, *::after {{ transition: none !important; animation: none !important; }}
  }}
  .shell {{
    max-width: 1200px;
    margin: 0 auto;
    padding: 16px 24px 48px;
  }}
  .topbar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    padding: 16px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    margin-bottom: 16px;
  }}
  .brand h1 {{
    margin: 0;
    font-size: 18px;
    font-weight: 600;
    letter-spacing: -0.02em;
  }}
  .brand .sub {{
    font-size: 12px;
    color: var(--text-muted);
    margin-top: 2px;
  }}
  .kpi-row {{
    display: flex;
    flex-wrap: wrap;
    gap: 16px;
  }}
  .kpi {{
    display: flex;
    flex-direction: column;
    padding-right: 16px;
    border-right: 1px solid var(--border);
  }}
  .kpi:first-child {{ border-right: none; padding-right: 0; }}
  .kpi .label {{ font-size: 11px; color: var(--text-muted); }}
  .kpi .value {{ font-size: 15px; font-weight: 600; color: var(--text); }}
  .layout {{
    display: grid;
    grid-template-columns: 240px 1fr;
    gap: 16px;
    align-items: start;
  }}
  @media (max-width: 860px) {{
    .layout {{ grid-template-columns: 1fr; }}
  }}
  .sidebar {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px;
  }}
  .sidebar-title {{
    font-size: 12px;
    font-weight: 600;
    color: var(--text-muted);
    padding: 4px 8px 8px;
    border-bottom: 1px solid var(--border);
    margin-bottom: 8px;
  }}
  .ch-btn {{
    width: 100%;
    text-align: right;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 8px;
    color: var(--text);
    cursor: pointer;
    display: flex;
    flex-direction: column;
    gap: 4px;
    margin-bottom: 4px;
    transition: background 140ms cubic-bezier(0.25,0.46,0.45,0.94), border-color 140ms cubic-bezier(0.25,0.46,0.45,0.94);
  }}
  .ch-btn:hover {{ background: var(--interactive); }}
  .ch-btn[aria-selected="true"] {{
    background: var(--surface-elevated);
    border-color: var(--accent);
  }}
  .ch-top {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }}
  .ch-id {{ font-family: var(--font-mono); font-size: 12px; font-weight: 600; }}
  .ch-meta {{ font-size: 12px; color: var(--text-muted); }}
  .pill {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 9999px;
    font-size: 11px;
    font-weight: 600;
    font-family: var(--font-mono);
    border: 1px solid var(--border);
  }}
  .pill-good {{ color: var(--success); border-color: rgba(76, 183, 130, 0.35); }}
  .pill-warn {{ color: var(--warning); border-color: rgba(215, 166, 66, 0.35); }}
  .pill-bad {{ color: var(--danger); border-color: rgba(235, 87, 87, 0.35); }}
  .main {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: hidden;
  }}
  .tabs {{
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    padding: 8px 12px;
    background: var(--surface-elevated);
    border-bottom: 1px solid var(--border);
  }}
  .tab-btn {{
    height: 36px;
    padding: 0 12px;
    border: 1px solid transparent;
    border-radius: 6px;
    background: transparent;
    color: var(--text-muted);
    font-family: var(--font-ui);
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    transition: color 140ms cubic-bezier(0.25,0.46,0.45,0.94), background 140ms cubic-bezier(0.25,0.46,0.45,0.94);
  }}
  .tab-btn:hover {{ color: var(--text); background: var(--interactive); }}
  .tab-btn[aria-selected="true"] {{
    color: var(--accent-text);
    background: var(--accent);
  }}
  .panel {{ padding: 20px 24px; }}
  .panel-header {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 16px;
    padding-bottom: 12px;
    border-bottom: 1px solid var(--border);
  }}
  .panel-header h2 {{ margin: 0; font-size: 16px; font-weight: 600; }}
  .search-input {{
    height: 36px;
    min-width: 240px;
    padding: 0 12px;
    background: var(--bg);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 6px;
    font-family: var(--font-ui);
    font-size: 13px;
  }}
  .reader {{
    max-width: 65ch;
    margin: 0 auto;
    font-family: var(--font-ar);
    font-size: 18px;
    line-height: 1.85;
  }}
  .reader p {{
    margin: 0 0 16px;
    position: relative;
  }}
  .pnum {{
    display: inline-block;
    min-width: 32px;
    margin-left: 8px;
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--text-muted);
    font-variant-numeric: tabular-nums;
    user-select: none;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }}
  th, td {{
    padding: 10px 12px;
    border-bottom: 1px solid var(--border);
    vertical-align: top;
    text-align: right;
  }}
  th {{
    color: var(--text-muted);
    font-weight: 500;
    font-size: 12px;
    background: var(--surface-elevated);
  }}
  .cell-ar {{ font-family: var(--font-ar); font-size: 16px; line-height: 1.75; width: 52%; }}
  .cell-en {{ direction: ltr; text-align: left; color: var(--text-muted); width: 42%; font-size: 13px; line-height: 1.55; }}
  .metric-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
    gap: 12px;
    margin-bottom: 20px;
  }}
  .metric-card {{
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 12px;
  }}
  .metric-card .m-label {{ font-size: 11px; color: var(--text-muted); }}
  .metric-card .m-val {{ font-size: 20px; font-weight: 600; margin-top: 4px; }}
  .bar-row {{
    display: grid;
    grid-template-columns: 160px 1fr 48px;
    gap: 12px;
    align-items: center;
    padding: 6px 0;
    border-bottom: 1px solid var(--border);
  }}
  .bar-track {{
    height: 8px;
    background: var(--interactive);
    border-radius: 9999px;
    overflow: hidden;
  }}
  .bar-fill {{
    height: 100%;
    background: var(--accent);
    border-radius: 9999px;
  }}
  .issue-item {{
    padding: 8px 12px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    margin-bottom: 8px;
    font-size: 13px;
  }}
  .empty {{ color: var(--text-muted); padding: 24px 0; text-align: center; }}
  .section-gap {{ margin-top: 24px; }}
</style>
</head>
<body>
<div class="shell">
  <header class="topbar">
    <div class="brand">
      <h1 id="proj-title">Shaula Workbench</h1>
      <div class="sub" id="proj-sub"></div>
    </div>
    <div class="kpi-row">
      <div class="kpi"><span class="label">الفصول</span><span class="value tabular" id="kpi-chapters">0</span></div>
      <div class="kpi"><span class="label">الكلمات العربية</span><span class="value tabular" id="kpi-words">0</span></div>
      <div class="kpi"><span class="label">متوسط التدقيق</span><span class="value tabular" id="kpi-score">0</span></div>
      <div class="kpi"><span class="label">التكلفة التقديرية</span><span class="value tabular" id="kpi-cost">$0.00</span></div>
    </div>
  </header>

  <div class="layout">
    <aside class="sidebar" aria-label="قائمة الفصول">
      <div class="sidebar-title">الفصول المترجمة</div>
      <div id="chapter-list"></div>
    </aside>

    <main class="main">
      <nav class="tabs" role="tablist" aria-label="أقسام منصة شاولا">
        <button class="tab-btn" role="tab" data-tab="reader" aria-selected="true">القراءة الأدبية</button>
        <button class="tab-btn" role="tab" data-tab="parallel" aria-selected="false">المقارنة المتوازية</button>
        <button class="tab-btn" role="tab" data-tab="audit" aria-selected="false">التدقيق وجودة الصوت</button>
        <button class="tab-btn" role="tab" data-tab="glossary" aria-selected="false">القاموس والشخصيات</button>
      </nav>
      <section class="panel" id="panel-content"></section>
    </main>
  </div>
</div>

<script id="shaula-data" type="application/json">{safe_json}</script>
<script>
(function() {{
  const DATA = JSON.parse(document.getElementById("shaula-data").textContent);
  let activeChapterIdx = 0;
  let activeTab = "reader";
  let searchTerm = "";

  const esc = (s) => String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

  const pillClass = (score) => score >= 95 ? "pill-good" : score >= 80 ? "pill-warn" : "pill-bad";

  document.getElementById("proj-title").textContent = DATA.project.title_ar || DATA.project.title || DATA.project.slug;
  document.getElementById("proj-sub").textContent =
    `${{DATA.project.slug}} · ${{DATA.project.tone}} · ${{DATA.project.analyzer}} + ${{DATA.project.writer}}`;
  document.getElementById("kpi-chapters").textContent = String(DATA.summary.chapter_count);
  document.getElementById("kpi-words").textContent = DATA.summary.total_ar_words.toLocaleString("en-US");
  document.getElementById("kpi-score").textContent = `${{DATA.summary.avg_audit_score}}/100`;
  document.getElementById("kpi-cost").textContent = `$${{DATA.summary.cost_usd.toFixed(4)}}`;

  function renderChapters() {{
    const el = document.getElementById("chapter-list");
    if (!DATA.chapters.length) {{
      el.innerHTML = `<div class="empty">لا توجد فصول مترجمة بعد</div>`;
      return;
    }}
    el.innerHTML = DATA.chapters.map((ch, idx) => `
      <button class="ch-btn" data-idx="${{idx}}" aria-selected="${{idx === activeChapterIdx}}">
        <div class="ch-top">
          <span class="ch-id">${{esc(ch.id)}}</span>
          <span class="pill ${{pillClass(ch.audit.score)}}">${{esc(ch.audit.grade)}} ${{ch.audit.score}}</span>
        </div>
        <div class="ch-meta">${{esc(ch.title_ar || "—")}} · <span class="tabular">${{ch.audit.ar_words}}</span> كلمة</div>
      </button>
    `).join("");
    el.querySelectorAll(".ch-btn").forEach((btn) => {{
      btn.addEventListener("click", () => {{
        activeChapterIdx = Number(btn.dataset.idx);
        renderChapters();
        renderPanel();
      }});
    }});
  }}

  function renderReader(ch) {{
    const paras = ch.ar_paragraphs.map((p, i) =>
      `<p><span class="pnum">${{i + 1}}</span>${{esc(p)}}</p>`
    ).join("");
    return `
      <div class="panel-header">
        <h2>${{esc(ch.title_ar || ch.id)}}</h2>
        <span class="pill ${{pillClass(ch.audit.score)}}">${{esc(ch.audit.grade)}} · ${{ch.audit.score}}/100</span>
      </div>
      <article class="reader">${{paras}}</article>
    `;
  }}

  function renderParallel(ch) {{
    const q = searchTerm.trim().toLowerCase();
    const maxLen = Math.max(ch.ar_paragraphs.length, ch.en_paragraphs.length);
    const rows = [];
    for (let i = 0; i < maxLen; i++) {{
      const ar = ch.ar_paragraphs[i] || "";
      const en = ch.en_paragraphs[i] || "";
      if (q && !ar.toLowerCase().includes(q) && !en.toLowerCase().includes(q)) continue;
      rows.push(`<tr><td class="tabular" style="width:40px;color:var(--text-muted)">${{i + 1}}</td><td class="cell-ar">${{esc(ar)}}</td><td class="cell-en">${{esc(en)}}</td></tr>`);
    }}
    return `
      <div class="panel-header">
        <h2>المقارنة المتوازية — ${{esc(ch.id)}}</h2>
        <input class="search-input" id="panel-search" type="search" placeholder="ابحث في الفقرات..." value="${{esc(searchTerm)}}">
      </div>
      <table>
        <thead><tr><th>#</th><th>العربية</th><th style="direction:ltr;text-align:left">English</th></tr></thead>
        <tbody>${{rows.join("") || `<tr><td colspan="3" class="empty">لا توجد نتائج مطابقة</td></tr>`}}</tbody>
      </table>
    `;
  }}

  function renderAudit(ch) {{
    const a = ch.audit;
    const mentions = Object.entries(a.character_mentions || {{}});
    const maxM = mentions.length ? Math.max(...mentions.map((m) => m[1])) : 1;
    const mentionBars = mentions.slice(0, 12).map(([name, cnt]) => `
      <div class="bar-row">
        <span>${{esc(name)}}</span>
        <div class="bar-track"><div class="bar-fill" style="width:${{Math.round((cnt / maxM) * 100)}}%"></div></div>
        <span class="tabular" style="text-align:left">${{cnt}}</span>
      </div>
    `).join("") || `<div class="empty">لا توجد إشارات شخصيات مسجّلة</div>`;

    const issues = (a.issues || []).map((iss) => `<div class="issue-item">• ${{esc(iss)}}</div>`).join("")
      || `<div class="issue-item" style="color:var(--success)">لا توجد ملاحظات أو تحذيرات في هذا الفصل.</div>`;

    return `
      <div class="panel-header">
        <h2>تقرير التدقيق وجودة الصوت — ${{esc(ch.id)}}</h2>
        <span class="pill ${{pillClass(a.score)}}">${{esc(a.grade)}} · ${{a.score}}/100</span>
      </div>
      <div class="metric-grid">
        <div class="metric-card"><div class="m-label">مكافحة العرنجية</div><div class="m-val tabular">${{a.aranjiyyah_score}}/100</div></div>
        <div class="metric-card"><div class="m-label">نسبة الطول AR/EN</div><div class="m-val tabular">${{a.ar_en_ratio ?? "n/a"}}</div></div>
        <div class="metric-card"><div class="m-label">تعارض تذكير/تأنيث</div><div class="m-val tabular">${{(a.gender_mismatches || []).length}}</div></div>
        <div class="metric-card"><div class="m-label">أقواس غير متوازنة</div><div class="m-val tabular">${{(a.unbalanced_quotes || []).length}}</div></div>
        <div class="metric-card"><div class="m-label">التكرار</div><div class="m-val tabular">${{(a.duplicates || []).length}}</div></div>
        <div class="metric-card"><div class="m-label">نسبة الحوار</div><div class="m-val tabular">${{Math.round((a.dialogue_ratio || 0) * 100)}}%</div></div>
      </div>
      <h3>الملاحظات</h3>
      ${{issues}}
      <h3 class="section-gap">تكرار ظهور الشخصيات</h3>
      ${{mentionBars}}
    `;
  }}

  function renderGlossary() {{
    const q = searchTerm.trim().toLowerCase();
    const gRows = DATA.glossary.filter((e) =>
      !q || [e.en, e.jp, e.ar, e.category].some((v) => String(v || "").toLowerCase().includes(q))
    ).map((e) => `
      <tr>
        <td style="direction:ltr;text-align:left">${{esc(e.en)}}</td>
        <td>${{esc(e.jp)}}</td>
        <td>${{esc(e.ar)}}</td>
        <td><span class="pill">${{esc(e.category)}}</span></td>
      </tr>
    `).join("");

    const cRows = DATA.characters.filter((c) =>
      !q || [c.name_en, c.name_ar, c.gender, c.voice_notes].some((v) => String(v || "").toLowerCase().includes(q))
    ).map((c) => `
      <tr>
        <td>${{esc(c.name_ar)}}<div style="font-size:11px;color:var(--text-muted);direction:ltr;text-align:right">${{esc(c.name_en)}}</div></td>
        <td>${{esc(c.gender)}}</td>
        <td style="max-width:46ch">${{esc(c.voice_notes || "—")}}</td>
      </tr>
    `).join("");

    return `
      <div class="panel-header">
        <h2>القاموس ودليل الشخصيات</h2>
        <input class="search-input" id="panel-search" type="search" placeholder="ابحث عن مصطلح أو شخصية..." value="${{esc(searchTerm)}}">
      </div>
      <h3>المصطلحات (${{DATA.glossary.length}})</h3>
      <table>
        <thead><tr><th style="direction:ltr;text-align:left">English</th><th>日本語</th><th>العربية</th><th>التصنيف</th></tr></thead>
        <tbody>${{gRows || `<tr><td colspan="4" class="empty">لا توجد مصطلحات مطابقة</td></tr>`}}</tbody>
      </table>
      <h3 class="section-gap">الشخصيات (${{DATA.characters.length}})</h3>
      <table>
        <thead><tr><th>الشخصية</th><th>الجنس</th><th>ملاحظات النبرة والأسلوب</th></tr></thead>
        <tbody>${{cRows || `<tr><td colspan="3" class="empty">لا توجد شخصيات مطابقة</td></tr>`}}</tbody>
      </table>
    `;
  }}

  function renderPanel() {{
    const panel = document.getElementById("panel-content");
    if (activeTab === "glossary") {{
      panel.innerHTML = renderGlossary();
    }} else if (!DATA.chapters.length) {{
      panel.innerHTML = `<div class="empty">لا توجد فصول مترجمة لعرضها.</div>`;
    }} else {{
      const ch = DATA.chapters[activeChapterIdx] || DATA.chapters[0];
      if (activeTab === "reader") panel.innerHTML = renderReader(ch);
      else if (activeTab === "parallel") panel.innerHTML = renderParallel(ch);
      else if (activeTab === "audit") panel.innerHTML = renderAudit(ch);
    }}
    const search = document.getElementById("panel-search");
    if (search) {{
      search.addEventListener("input", (e) => {{
        searchTerm = e.target.value;
        renderPanel();
        const next = document.getElementById("panel-search");
        if (next) {{
          next.focus();
          next.setSelectionRange(searchTerm.length, searchTerm.length);
        }}
      }});
    }}
  }}

  document.querySelectorAll(".tab-btn").forEach((btn) => {{
    btn.addEventListener("click", () => {{
      activeTab = btn.dataset.tab;
      document.querySelectorAll(".tab-btn").forEach((b) =>
        b.setAttribute("aria-selected", String(b === btn))
      );
      renderPanel();
    }});
  }});

  renderChapters();
  renderPanel();
}})();
</script>
</body>
</html>
"""


def generate_workbench_html(
    pipeline: TranslationPipeline,
    output_path: Path | None = None,
) -> Path:
    """Generate a single-file Linear Precision RTL HTML interactive workbench."""
    payload = build_workbench_payload(pipeline)
    out = output_path or (Path("exports") / f"{payload['project']['slug']}-workbench.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_render_workbench_html(payload), encoding="utf-8")
    return out


def serve_workbench(html_path: Path, port: int = 8765) -> None:
    """Serve the workbench directory locally on 127.0.0.1."""
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler,
        directory=str(html_path.parent.resolve()),
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    print(f"Shaula Workbench serving at http://127.0.0.1:{port}/{html_path.name}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
