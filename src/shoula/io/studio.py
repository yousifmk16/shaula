"""Interactive 3-Pane RTL CAT Studio (`shoula studio`) built with `unslop · Linear Precision`.

Zero-dependency local HTTP server (`ThreadingHTTPServer`) for human translators:
- Side-by-side EN | JP | editable RTL Arabic paragraph workspace
- Instant Anti-‘Aranjiyyah + morpho-syntax diagnostics (`POST /api/lint`)
- Save edits back to `final.md` with Adaptive Translator Memory learning (`POST /api/save`)
- One-click locked glossary upsert (`POST /api/glossary`)
- Optional Balāgha rewrite copilot (`POST /api/rewrite`)
"""

from __future__ import annotations

import json
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from shoula.engines.adaptive_memory import (
    add_glossary_term_interactive,
    record_human_edit,
)
from shoula.engines.copilot import suggest_balagha_rewrites
from shoula.llm.base import LLMProvider
from shoula.pipeline.engine import DEFAULT_PROJECTS_DIR, TranslationPipeline
from shoula.style.linter import lint_arabic_text
from shoula.style.morpho_syntax import check_morpho_syntax

_PARA_SPLIT_RE = re.compile(r"\n{2,}")

_STUDIO_HTML = r"""<!doctype html>
<html lang="en" class="dark">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Shoula Studio · 3-Pane RTL Editor</title>
<style>
:root {
  color-scheme: dark;
  --unslop-color-background: #08090a;
  --unslop-color-surface: #0f1011;
  --unslop-color-surface-elevated: #161719;
  --unslop-color-text: #f7f8f8;
  --unslop-color-text-muted: #9297a1;
  --unslop-color-border: rgba(255,255,255,0.09);
  --unslop-color-accent: #5e6ad2;
  --unslop-color-accent-text: #ffffff;
  --unslop-color-interactive: #1c1e22;
  --unslop-color-success: #4cb782;
  --unslop-color-warning: #d7a642;
  --unslop-color-danger: #eb5757;
  --unslop-color-info: #70a5eb;
  --unslop-color-focus: #5e6ad2;
  --unslop-font-sans: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  --unslop-font-mono: "Berkeley Mono", SFMono-Regular, Consolas, monospace;
  --unslop-tracking-display: -0.045em;
  --unslop-tracking-body: -0.011em;
  --unslop-radius-sm: 4px;
  --unslop-radius-md: 6px;
  --unslop-radius-lg: 8px;
  --unslop-radius-full: 9999px;
  --unslop-duration: 140ms;
  --unslop-easing: cubic-bezier(0.25,0.46,0.45,0.94);
  --unslop-shadow-sm: 0 1px 2px rgba(0,0,0,0.24);
}
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  background: var(--unslop-color-background);
  color: var(--unslop-color-text);
  font-family: var(--unslop-font-sans);
  font-size: 14px;
  line-height: 1.5;
  letter-spacing: var(--unslop-tracking-body);
}
.topbar {
  position: sticky;
  top: 0;
  z-index: 10;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 24px;
  background: var(--unslop-color-surface);
  border-bottom: 1px solid var(--unslop-color-border);
}
.brand {
  display: flex;
  align-items: center;
  gap: 12px;
}
.brand h1 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  letter-spacing: var(--unslop-tracking-display);
}
.meta {
  font-family: var(--unslop-font-mono);
  font-size: 12px;
  color: var(--unslop-color-text-muted);
  font-variant-numeric: tabular-nums;
}
.glossary-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
input, textarea, button {
  font-family: inherit;
  font-size: 13px;
  color: var(--unslop-color-text);
  border-radius: var(--unslop-radius-md);
  border: 1px solid var(--unslop-color-border);
  transition: border-color var(--unslop-duration) var(--unslop-easing),
              background-color var(--unslop-duration) var(--unslop-easing);
}
input {
  height: 32px;
  padding: 0 12px;
  background: var(--unslop-color-background);
}
textarea {
  width: 100%;
  min-height: 84px;
  padding: 8px 12px;
  background: var(--unslop-color-background);
  line-height: 1.65;
  resize: vertical;
}
button {
  height: 32px;
  padding: 0 12px;
  background: var(--unslop-color-interactive);
  cursor: pointer;
  font-weight: 500;
}
button:hover { border-color: rgba(255,255,255,0.22); }
button.primary {
  background: var(--unslop-color-accent);
  color: var(--unslop-color-accent-text);
  border-color: var(--unslop-color-accent);
}
button:disabled { opacity: 0.45; cursor: not-allowed; }
:focus-visible {
  outline: 2px solid var(--unslop-color-focus);
  outline-offset: 2px;
}
.shell {
  max-width: 1200px;
  margin: 0 auto;
  padding: 20px 24px 48px;
}
.col-heads {
  display: grid;
  grid-template-columns: 64px 1fr 1fr 1.2fr;
  gap: 12px;
  padding: 8px 12px;
  color: var(--unslop-color-text-muted);
  font-size: 12px;
  font-weight: 500;
  border-bottom: 1px solid var(--unslop-color-border);
}
.row {
  display: grid;
  grid-template-columns: 64px 1fr 1fr 1.2fr;
  gap: 12px;
  padding: 16px 12px;
  border-bottom: 1px solid var(--unslop-color-border);
  background: var(--unslop-color-surface);
  align-items: start;
}
.row:hover { background: var(--unslop-color-surface-elevated); }
.uid {
  font-family: var(--unslop-font-mono);
  font-size: 12px;
  color: var(--unslop-color-text-muted);
  font-variant-numeric: tabular-nums;
  padding-top: 8px;
}
.pane {
  font-size: 13px;
  line-height: 1.55;
  color: var(--unslop-color-text);
  white-space: pre-wrap;
  max-width: 65ch;
}
.pane.muted { color: var(--unslop-color-text-muted); }
.actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 8px;
}
.btn-group { display: flex; gap: 8px; }
.badge {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 8px;
  border-radius: var(--unslop-radius-full);
  font-size: 12px;
  font-family: var(--unslop-font-mono);
  font-variant-numeric: tabular-nums;
  border: 1px solid var(--unslop-color-border);
}
.badge.ok { color: var(--unslop-color-success); }
.badge.warn { color: var(--unslop-color-warning); }
.badge.err { color: var(--unslop-color-danger); }
.diag {
  margin-top: 8px;
  font-size: 12px;
  color: var(--unslop-color-text-muted);
  white-space: pre-wrap;
  direction: rtl;
  text-align: right;
}
@media (max-width: 960px) {
  .col-heads { display: none; }
  .row { grid-template-columns: 1fr; }
}
@media (prefers-reduced-motion: reduce) {
  * { transition: none !important; }
}
</style>
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <h1>Shoula Studio · شولة</h1>
      <span id="meta" class="meta">Loading…</span>
    </div>
    <form id="glossary-form" class="glossary-bar">
      <input id="gl-en" type="text" placeholder="EN term" aria-label="English glossary term" />
      <input id="gl-ar" type="text" dir="rtl" placeholder="المقابل العربي" aria-label="Arabic glossary term" />
      <button type="submit">Lock term</button>
      <span id="gl-status" class="meta"></span>
    </form>
  </header>
  <main class="shell">
    <div class="col-heads">
      <div>ID</div>
      <div>English Source</div>
      <div>Japanese Reference</div>
      <div>Arabic Literary Draft (RTL)</div>
    </div>
    <div id="rows"></div>
  </main>
<script>
const rowsEl = document.getElementById('rows');
const metaEl = document.getElementById('meta');

async function postJson(url, body) {
  const res = await fetch(url, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body),
  });
  return res.json();
}

function renderRow(item) {
  const row = document.createElement('section');
  row.className = 'row';
  const uid = document.createElement('div');
  uid.className = 'uid';
  uid.textContent = item.id;

  const enPane = document.createElement('div');
  enPane.className = 'pane';
  enPane.textContent = item.en || '—';

  const jpPane = document.createElement('div');
  jpPane.className = 'pane muted';
  jpPane.textContent = item.jp || '—';

  const arCol = document.createElement('div');
  const ta = document.createElement('textarea');
  ta.dir = 'rtl';
  ta.value = item.ar || '';
  ta.dataset.orig = item.ar || '';
  ta.setAttribute('aria-label', `Arabic translation for ${item.id}`);

  const actions = document.createElement('div');
  actions.className = 'actions';
  const grp = document.createElement('div');
  grp.className = 'btn-group';
  const btnLint = document.createElement('button');
  btnLint.type = 'button';
  btnLint.textContent = 'Check';
  const btnRw = document.createElement('button');
  btnRw.type = 'button';
  btnRw.textContent = 'Copilot';
  const btnSave = document.createElement('button');
  btnSave.type = 'button';
  btnSave.className = 'primary';
  btnSave.textContent = 'Save & Learn';
  grp.append(btnLint, btnRw, btnSave);

  const badge = document.createElement('span');
  badge.className = 'badge';
  badge.textContent = 'Ready';
  actions.append(grp, badge);

  const diag = document.createElement('div');
  diag.className = 'diag';

  btnLint.onclick = async () => {
    const out = await postJson('/api/lint', {ar: ta.value});
    const issues = (out.lint_findings?.length || 0) + (out.morpho_findings?.length || 0);
    badge.className = 'badge ' + (issues === 0 ? 'ok' : 'warn');
    badge.textContent = `${out.aranjiyyah_score}/100 · ${issues} flag`;
    const lines = [
      ...(out.lint_findings || []).map(f => `• [${f.rule_id}] ${f.matched} ← ${f.suggestion}`),
      ...(out.morpho_findings || []).map(m => `• [${m.id}] ${m.matched} ← ${m.suggestion}`),
    ];
    diag.textContent = lines.join('\n');
  };

  btnRw.onclick = async () => {
    btnRw.disabled = true;
    const out = await postJson('/api/rewrite', {ar: ta.value, en_source: item.en});
    btnRw.disabled = false;
    const s = out.suggestions || {};
    const parts = [];
    if (s.crisp) parts.push(`موجز: ${s.crisp}`);
    if (s.elevated) parts.push(`أدبي: ${s.elevated}`);
    if (s.faithful) parts.push(`أمين: ${s.faithful}`);
    if (s.notes) parts.push(`ملاحظة: ${s.notes}`);
    diag.textContent = parts.length ? parts.join('\n') : `Offline score ${out.aranjiyyah_score}/100 (${(out.lint_findings||[]).length + (out.morpho_findings||[]).length} flags).`;
  };

  btnSave.onclick = async () => {
    btnSave.disabled = true;
    const out = await postJson('/api/save', {
      id: item.id,
      before_ar: ta.dataset.orig,
      after_ar: ta.value,
      en_context: item.en,
    });
    btnSave.disabled = false;
    if (out.saved) {
      ta.dataset.orig = ta.value;
      badge.className = 'badge ok';
      badge.textContent = `Saved (+${out.traps_added} trap)`;
    } else {
      badge.className = 'badge err';
      badge.textContent = out.error || 'Error';
    }
  };

  arCol.append(ta, actions, diag);
  row.append(uid, enPane, jpPane, arCol);
  return row;
}

async function loadChapter() {
  const res = await fetch('/api/chapter');
  const data = await res.json();
  metaEl.textContent = `${data.project} / ${data.chapter} · ${data.rows.length} units · ${data.glossary_count} locked terms`;
  rowsEl.innerHTML = '';
  for (const r of data.rows) rowsEl.appendChild(renderRow(r));
}

document.getElementById('glossary-form').onsubmit = async (e) => {
  e.preventDefault();
  const en = document.getElementById('gl-en').value.trim();
  const ar = document.getElementById('gl-ar').value.trim();
  if (!en || !ar) return;
  const out = await postJson('/api/glossary', {en, ar});
  document.getElementById('gl-status').textContent = `${out.action}: ${out.en} (${out.total_terms})`;
  document.getElementById('gl-en').value = '';
  document.getElementById('gl-ar').value = '';
};

loadChapter();
</script>
</body>
</html>
"""


def _split_paragraphs(text: str) -> list[str]:
    clean = text.lstrip("\ufeff").replace("\r\n", "\n").strip()
    if not clean:
        return []
    return [p.strip() for p in _PARA_SPLIT_RE.split(clean) if p.strip()]


def load_studio_chapter(
    pipe: TranslationPipeline,
    chapter_id: str,
) -> dict[str, Any]:
    """Load aligned EN | JP | AR paragraphs for a chapter inside the Studio."""
    cdir = pipe.chapter_dir(chapter_id)
    en_paras = _split_paragraphs((cdir / "source_en.txt").read_text(encoding="utf-8")) if (cdir / "source_en.txt").exists() else []
    jp_paras = _split_paragraphs((cdir / "source_jp.txt").read_text(encoding="utf-8")) if (cdir / "source_jp.txt").exists() else []
    ar_path = cdir / "final.md"
    ar_paras = _split_paragraphs(ar_path.read_text(encoding="utf-8")) if ar_path.exists() else []

    total = max(len(en_paras), len(jp_paras), len(ar_paras))
    rows: list[dict[str, str]] = []
    for idx in range(total):
        rows.append(
            {
                "id": f"P{idx + 1:03d}",
                "en": en_paras[idx] if idx < len(en_paras) else "",
                "jp": jp_paras[idx] if idx < len(jp_paras) else "",
                "ar": ar_paras[idx] if idx < len(ar_paras) else "",
            }
        )
    glossary = pipe.load_glossary()
    return {
        "project": pipe.slug,
        "chapter": chapter_id,
        "rows": rows,
        "glossary_count": len(glossary.entries),
    }


def create_studio_server(
    slug: str,
    chapter_id: str,
    *,
    host: str = "127.0.0.1",
    port: int = 8788,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
    copilot_provider: LLMProvider | None = None,
) -> ThreadingHTTPServer:
    """Create the local 3-pane RTL Studio HTTP server."""
    pipe = TranslationPipeline(slug, projects_dir=projects_dir)
    cdir = pipe.chapter_dir(chapter_id)
    ar_path = cdir / "final.md"

    class StudioHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = self.rfile.read(length) if length > 0 else b"{}"
            parsed = json.loads(body.decode("utf-8"))
            return parsed if isinstance(parsed, dict) else {}

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/":
                raw = _STUDIO_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if path == "/api/chapter":
                self._send_json(load_studio_chapter(pipe, chapter_id))
                return
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            try:
                data = self._read_json()
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._send_json({"error": f"Invalid JSON: {exc}"}, status=HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/lint":
                ar = str(data.get("ar", ""))
                report = lint_arabic_text(ar)
                morpho = check_morpho_syntax(ar)
                self._send_json(
                    {
                        "aranjiyyah_score": report.score,
                        "lint_findings": [
                            {
                                "rule_id": f.rule_id,
                                "severity": f.severity,
                                "matched": f.matched_text,
                                "suggestion": f.suggestion,
                                "line": f.line,
                            }
                            for f in report.findings
                        ],
                        "morpho_findings": morpho,
                    }
                )
                return

            if path == "/api/save":
                uid = str(data.get("id", "")).strip()
                before_ar = str(data.get("before_ar", ""))
                after_ar = str(data.get("after_ar", "")).strip()
                en_ctx = str(data.get("en_context", ""))
                m = re.match(r"^P(\d+)$", uid)
                if not m:
                    self._send_json({"saved": False, "error": "Invalid paragraph ID"}, status=HTTPStatus.BAD_REQUEST)
                    return
                idx = int(m.group(1)) - 1
                ar_paras = _split_paragraphs(ar_path.read_text(encoding="utf-8")) if ar_path.exists() else []
                while len(ar_paras) <= idx:
                    ar_paras.append("")
                ar_paras[idx] = after_ar
                ar_path.parent.mkdir(parents=True, exist_ok=True)
                ar_path.write_text("\n\n".join(ar_paras).strip() + "\n", encoding="utf-8")

                learn_res = record_human_edit(
                    pipe.project_dir,
                    before_ar,
                    after_ar,
                    en_context=en_ctx,
                )
                self._send_json({"saved": True, "id": uid, **learn_res})
                return

            if path == "/api/glossary":
                try:
                    out = add_glossary_term_interactive(
                        pipe.project_dir,
                        str(data.get("en", "")),
                        str(data.get("ar", "")),
                        jp_term=str(data.get("jp", "")),
                        category=str(data.get("category", "term")),
                        note=str(data.get("note", "")),
                    )
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return
                self._send_json(out)
                return

            if path == "/api/rewrite":
                out = suggest_balagha_rewrites(
                    str(data.get("ar", "")),
                    en_source=str(data.get("en_source", "")),
                    provider=copilot_provider,
                )
                self._send_json(out)
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    return ThreadingHTTPServer((host, port), StudioHandler)
