"""Zero-dependency Linear Precision (`unslop`) local drag-and-drop web UI for Shoula."""

from __future__ import annotations

import json
import threading
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from shoula.drop import translate_raw_text
from shoula.llm.providers import load_claude_quota

_DROPZONE_HTML = r"""<!doctype html>
<html lang="en" class="dark">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Shoula · Dual-Model Dropzone</title>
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
  --unslop-font-sans: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  --unslop-font-mono: "Berkeley Mono", SFMono-Regular, Consolas, monospace;
  --unslop-radius-md: 6px;
  --unslop-radius-lg: 8px;
  --unslop-duration: 140ms;
  --unslop-easing: cubic-bezier(0.25,0.46,0.45,0.94);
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
  letter-spacing: -0.011em;
}
.shell {
  max-width: 1200px;
  margin: 0 auto;
  padding: 20px 24px 40px;
}
header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--unslop-color-border);
  margin-bottom: 20px;
}
.brand { display: flex; align-items: baseline; gap: 12px; }
h1 {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
  letter-spacing: -0.045em;
}
.subtitle {
  color: var(--unslop-color-text-muted);
  font-size: 13px;
}
.status-strip {
  display: flex;
  align-items: center;
  gap: 12px;
  font-variant-numeric: tabular-nums;
  font-size: 12px;
  color: var(--unslop-color-text-muted);
}
.pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border: 1px solid var(--unslop-color-border);
  border-radius: 9999px;
  background: var(--unslop-color-surface);
  color: var(--unslop-color-text);
}
.dot { width: 6px; height: 6px; border-radius: 9999px; background: var(--unslop-color-success); }
.grid {
  display: grid;
  grid-template-columns: repeat(12, minmax(0, 1fr));
  gap: 16px;
  align-items: start;
}
.panel {
  background: var(--unslop-color-surface);
  border: 1px solid var(--unslop-color-border);
  border-radius: var(--unslop-radius-lg);
  padding: 16px;
}
.col-left { grid-column: span 5; }
.col-right { grid-column: span 7; }
@media (max-width: 900px) {
  .col-left, .col-right { grid-column: span 12; }
}
.panel-title {
  margin: 0 0 12px;
  font-size: 13px;
  font-weight: 600;
  color: var(--unslop-color-text);
}
.dropzone {
  border: 1px dashed var(--unslop-color-border);
  border-radius: var(--unslop-radius-md);
  background: var(--unslop-color-background);
  padding: 20px 16px;
  text-align: center;
  cursor: pointer;
  transition: border-color var(--unslop-duration) var(--unslop-easing), background var(--unslop-duration) var(--unslop-easing);
  margin-bottom: 12px;
}
.dropzone.active, .dropzone:hover {
  border-color: var(--unslop-color-accent);
  background: var(--unslop-color-surface-elevated);
}
.dropzone strong { display: block; font-size: 13px; font-weight: 500; margin-bottom: 4px; }
.dropzone span { font-size: 12px; color: var(--unslop-color-text-muted); }
label {
  display: block;
  font-size: 12px;
  color: var(--unslop-color-text-muted);
  margin-bottom: 4px;
}
textarea, select, input[type="text"] {
  width: 100%;
  background: var(--unslop-color-background);
  color: var(--unslop-color-text);
  border: 1px solid var(--unslop-color-border);
  border-radius: var(--unslop-radius-md);
  padding: 8px 10px;
  font-family: inherit;
  font-size: 13px;
  transition: border-color var(--unslop-duration) var(--unslop-easing);
}
textarea:focus, select:focus, input[type="text"]:focus, button:focus-visible {
  outline: 2px solid var(--unslop-color-accent);
  outline-offset: 1px;
}
textarea {
  min-height: 220px;
  resize: vertical;
  font-family: var(--unslop-font-mono);
  font-size: 12px;
  line-height: 1.5;
  margin-bottom: 12px;
}
.row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin-bottom: 12px;
}
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 36px;
  padding: 0 14px;
  border-radius: var(--unslop-radius-md);
  border: 1px solid var(--unslop-color-border);
  background: var(--unslop-color-interactive);
  color: var(--unslop-color-text);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: opacity var(--unslop-duration) var(--unslop-easing), background var(--unslop-duration) var(--unslop-easing);
}
.btn:hover:not(:disabled) { opacity: 0.92; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary {
  width: 100%;
  background: var(--unslop-color-accent);
  border-color: var(--unslop-color-accent);
  color: var(--unslop-color-accent-text);
}
.out-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}
.out-actions { display: flex; gap: 8px; }
.metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
  margin-bottom: 12px;
}
.metric {
  background: var(--unslop-color-background);
  border: 1px solid var(--unslop-color-border);
  border-radius: var(--unslop-radius-md);
  padding: 8px 10px;
}
.metric .k { font-size: 11px; color: var(--unslop-color-text-muted); }
.metric .v { font-size: 14px; font-weight: 600; font-variant-numeric: tabular-nums; }
.output-box {
  background: var(--unslop-color-background);
  border: 1px solid var(--unslop-color-border);
  border-radius: var(--unslop-radius-md);
  padding: 16px;
  min-height: 360px;
  max-height: 65vh;
  overflow: auto;
  white-space: pre-wrap;
  line-height: 1.75;
  font-size: 15px;
}
.output-box.rtl { direction: rtl; text-align: right; max-width: none; }
.split-view {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.msg {
  font-size: 12px;
  padding: 8px 10px;
  border-radius: var(--unslop-radius-md);
  border: 1px solid var(--unslop-color-border);
  margin-top: 10px;
  color: var(--unslop-color-text-muted);
}
.msg.error { border-color: var(--unslop-color-danger); color: var(--unslop-color-danger); }
.msg.ok { border-color: var(--unslop-color-success); color: var(--unslop-color-success); }
.hidden { display: none !important; }
@media (prefers-reduced-motion: reduce) {
  * { transition: none !important; animation: none !important; }
}
</style>
</head>
<body>
<div class="shell">
  <header>
    <div class="brand">
      <h1>Shoula</h1>
      <span class="subtitle">Gemini 4 Neon → Claude Opus · Automated Arabic Pipeline</span>
    </div>
    <div class="status-strip">
      <span class="pill"><span class="dot"></span><span id="quota-pill">Quota: checking…</span></span>
    </div>
  </header>

  <main class="grid">
    <section class="panel col-left" aria-label="Source input">
      <h2 class="panel-title">Drop Chapter or Script</h2>
      <div id="dropzone" class="dropzone" tabindex="0" role="button" aria-label="Upload file">
        <strong id="dz-label">Drop file here or click to browse</strong>
        <span>.txt · .md · .srt · .vtt · .ass · .fountain · .html</span>
        <input id="file-input" type="file" class="hidden" accept=".txt,.md,.srt,.vtt,.ass,.fountain,.html,.htm" />
      </div>

      <label for="source-text">Or paste text / script directly</label>
      <textarea id="source-text" placeholder="Paste any Re:Zero chapter, subtitle cues, VN dialogue, screenplay, or article…"></textarea>

      <div class="row">
        <div>
          <label for="format-select">Format</label>
          <select id="format-select">
            <option value="auto">Auto-detect</option>
            <option value="novel">Novel</option>
            <option value="srt">SRT Subtitles</option>
            <option value="vtt">WebVTT</option>
            <option value="ass">ASS Subtitles</option>
            <option value="vn_script">VN / Game Script</option>
            <option value="screenplay">Screenplay</option>
            <option value="article">Markdown Article</option>
          </select>
        </div>
        <div>
          <label for="project-select">Project Bible</label>
          <select id="project-select">
            <option value="">Auto-detect (Re:Zero)</option>
            <option value="rezero-arc7">Re:Zero Arc 7</option>
            <option value="standalone">Standalone (none)</option>
          </select>
        </div>
      </div>

      <button id="translate-btn" class="btn btn-primary" type="button">Translate with Neon + Opus</button>
      <div id="job-status" class="msg hidden" role="status" aria-live="polite"></div>
    </section>

    <section class="panel col-right" aria-label="Arabic output">
      <div class="out-head">
        <h2 class="panel-title" style="margin:0;">Arabic Output</h2>
        <div class="out-actions">
          <button id="toggle-view" class="btn" type="button" disabled>Side-by-Side</button>
          <button id="copy-btn" class="btn" type="button" disabled>Copy</button>
          <button id="dl-btn" class="btn" type="button" disabled>Download</button>
        </div>
      </div>

      <div class="metrics" aria-label="Translation metrics">
        <div class="metric"><div class="k">Format</div><div class="v" id="m-fmt">—</div></div>
        <div class="metric"><div class="k">Audit Grade</div><div class="v" id="m-grade">—</div></div>
        <div class="metric"><div class="k">Anti-‘Aranjiyyah</div><div class="v" id="m-aran">—</div></div>
        <div class="metric"><div class="k">Locked Terms</div><div class="v" id="m-terms">—</div></div>
      </div>

      <div id="single-out" class="output-box rtl" dir="rtl">ستظهر الترجمة العربية هنا فور اكتمال المعالجة.</div>
      <div id="split-out" class="split-view hidden">
        <div id="split-src" class="output-box" style="font-family:var(--unslop-font-mono);font-size:12px;"></div>
        <div id="split-ar" class="output-box rtl" dir="rtl"></div>
      </div>
    </section>
  </main>
</div>

<script>
let currentFilename = "pasted.txt";
let currentJobId = null;
let currentAr = "";
let currentSrc = "";
let splitMode = false;

const dz = document.getElementById("dropzone");
const fi = document.getElementById("file-input");
const srcEl = document.getElementById("source-text");
const btn = document.getElementById("translate-btn");
const statusEl = document.getElementById("job-status");
const singleOut = document.getElementById("single-out");
const splitOut = document.getElementById("split-out");
const splitSrc = document.getElementById("split-src");
const splitAr = document.getElementById("split-ar");
const toggleBtn = document.getElementById("toggle-view");
const copyBtn = document.getElementById("copy-btn");
const dlBtn = document.getElementById("dl-btn");

function setStatus(text, kind) {
  statusEl.className = "msg " + (kind || "");
  statusEl.textContent = text;
  statusEl.classList.remove("hidden");
}

async function refreshQuota() {
  try {
    const r = await fetch("/api/status");
    const d = await r.json();
    const q = d.quota_5h_pct != null ? d.quota_5h_pct.toFixed(0) + "% / 95%" : "ready";
    document.getElementById("quota-pill").textContent = "Claude 5h: " + q;
  } catch {
    document.getElementById("quota-pill").textContent = "Offline";
  }
}
refreshQuota();

function loadFile(file) {
  if (!file) return;
  currentFilename = file.name;
  document.getElementById("dz-label").textContent = "Loaded: " + file.name;
  const reader = new FileReader();
  reader.onload = () => { srcEl.value = String(reader.result || ""); };
  reader.readAsText(file, "utf-8");
}

dz.addEventListener("click", () => fi.click());
dz.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fi.click(); } });
fi.addEventListener("change", () => loadFile(fi.files[0]));
dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("active"); });
dz.addEventListener("dragleave", () => dz.classList.remove("active"));
dz.addEventListener("drop", (e) => {
  e.preventDefault();
  dz.classList.remove("active");
  loadFile(e.dataTransfer.files[0]);
});

async function pollJob(id) {
  const r = await fetch("/api/jobs/" + id);
  const d = await r.json();
  if (d.status === "running" || d.status === "queued") {
    setStatus("Translating (" + currentFilename + ") with Gemini 4 Neon → Claude Opus…");
    setTimeout(() => pollJob(id), 1500);
    return;
  }
  btn.disabled = false;
  refreshQuota();
  if (d.status === "error") {
    setStatus("Error: " + (d.error || "failed"), "error");
    return;
  }
  currentAr = d.arabic_text || "";
  singleOut.textContent = currentAr;
  splitSrc.textContent = currentSrc;
  splitAr.textContent = currentAr;
  const m = d.result || {};
  document.getElementById("m-fmt").textContent = m.script_format || "—";
  document.getElementById("m-grade").textContent = (m.audit_grade || "—") + (m.audit_score != null ? " (" + m.audit_score + ")" : "");
  document.getElementById("m-aran").textContent = m.aranjiyyah_score != null ? m.aranjiyyah_score + "/100" : "—";
  document.getElementById("m-terms").textContent = m.locked_terms_count != null ? String(m.locked_terms_count) : "0";
  toggleBtn.disabled = false;
  copyBtn.disabled = false;
  dlBtn.disabled = false;
  setStatus("Done · " + (m.translated_units || 0) + "/" + (m.total_units || 0) + " units · Patched: " + (m.patched || 0), "ok");
}

btn.addEventListener("click", async () => {
  const text = srcEl.value.trim();
  if (!text) { setStatus("Drop a file or paste text first.", "error"); return; }
  currentSrc = srcEl.value;
  btn.disabled = true;
  setStatus("Queueing job…");
  try {
    const r = await fetch("/api/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        filename: currentFilename,
        text: currentSrc,
        format: document.getElementById("format-select").value,
        project: document.getElementById("project-select").value || null,
      }),
    });
    const d = await r.json();
    if (!r.ok) { btn.disabled = false; setStatus(d.error || "Failed to start job", "error"); return; }
    currentJobId = d.job_id;
    pollJob(d.job_id);
  } catch (err) {
    btn.disabled = false;
    setStatus(String(err), "error");
  }
});

toggleBtn.addEventListener("click", () => {
  splitMode = !splitMode;
  singleOut.classList.toggle("hidden", splitMode);
  splitOut.classList.toggle("hidden", !splitMode);
  toggleBtn.textContent = splitMode ? "Single View" : "Side-by-Side";
});

copyBtn.addEventListener("click", async () => {
  await navigator.clipboard.writeText(currentAr);
  setStatus("Copied Arabic output to clipboard.", "ok");
});

dlBtn.addEventListener("click", () => {
  if (currentJobId) window.location.href = "/api/jobs/" + currentJobId + "/download";
});
</script>
</body>
</html>
"""


def get_dropzone_html() -> str:
    """Return the self-contained Linear Precision drag-and-drop UI HTML."""
    return _DROPZONE_HTML


def create_dropzone_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    *,
    output_dir: Path = Path("drop/outbox"),
    brief_model: str = "agy-cli:gemini-4-neon-high",
    writer_model: str = "claude-cli:claude-opus-5-6",
    provider_override: str | None = None,
) -> ThreadingHTTPServer:
    """Create a local `ThreadingHTTPServer` serving the Shoula Dropzone UI & async job API."""
    jobs: dict[str, dict[str, Any]] = {}
    lock = threading.Lock()

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/" or path == "/index.html":
                raw = _DROPZONE_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if path == "/api/status":
                q = load_claude_quota()
                pct = (
                    (q.get("unifiedWindows") or {}).get("five_hour", {}).get("utilization")
                    if isinstance(q, dict)
                    else None
                )
                self._send_json(
                    {
                        "ok": True,
                        "brief_model": brief_model,
                        "writer_model": writer_model,
                        "quota_5h_pct": round(pct * 100.0, 1) if pct is not None else None,
                    }
                )
                return

            if path.startswith("/api/jobs/"):
                parts = path.strip("/").split("/")
                if len(parts) == 3:
                    jid = parts[2]
                    with lock:
                        job = jobs.get(jid)
                    if not job:
                        self._send_json({"error": "Job not found"}, HTTPStatus.NOT_FOUND)
                        return
                    self._send_json(job)
                    return
                if len(parts) == 4 and parts[3] == "download":
                    jid = parts[2]
                    with lock:
                        job = jobs.get(jid)
                    if not job or job.get("status") != "done":
                        self._send_json({"error": "Output not ready"}, HTTPStatus.NOT_FOUND)
                        return
                    out_p = Path(job["result"]["output_path"])
                    raw = out_p.read_bytes()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header(
                        "Content-Disposition", f'attachment; filename="{out_p.name}"'
                    )
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if path != "/api/jobs":
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
                return
            length = int(self.headers.get("Content-Length", "0"))
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                self._send_json({"error": "Invalid JSON"}, HTTPStatus.BAD_REQUEST)
                return
            text = str(body.get("text", "")).strip()
            if not text:
                self._send_json({"error": "Text is empty"}, HTTPStatus.BAD_REQUEST)
                return
            filename = str(body.get("filename") or "pasted.txt")
            fmt = str(body.get("format") or "auto")
            proj_raw = body.get("project")
            project_slug: str | None = None
            if proj_raw == "standalone":
                project_slug = ""
            elif proj_raw:
                project_slug = str(proj_raw)

            jid = uuid.uuid4().hex[:10]
            with lock:
                jobs[jid] = {"job_id": jid, "status": "running", "filename": filename}

            def _run() -> None:
                try:
                    res = translate_raw_text(
                        text,
                        filename=filename,
                        output_dir=output_dir,
                        script_format=fmt,
                        project_slug=project_slug,
                        brief_model=brief_model,
                        writer_model=writer_model,
                        provider_override=provider_override,
                    )
                    ar_text = Path(res.output_path).read_text(encoding="utf-8")
                    with lock:
                        jobs[jid] = {
                            "job_id": jid,
                            "status": "done",
                            "filename": filename,
                            "result": res.to_dict(),
                            "arabic_text": ar_text,
                        }
                except Exception as exc:
                    with lock:
                        jobs[jid] = {
                            "job_id": jid,
                            "status": "error",
                            "filename": filename,
                            "error": str(exc),
                        }

            threading.Thread(target=_run, daemon=True).start()
            self._send_json({"job_id": jid, "status": "running"}, HTTPStatus.ACCEPTED)

    return ThreadingHTTPServer((host, port), _Handler)
