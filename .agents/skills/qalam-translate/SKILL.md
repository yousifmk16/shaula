---
name: qalam-translate
description: "Lean novel-to-Arabic translation workflow using Qalam's indexed ID|Arabic harness and surgical patching."
metadata:
  version: "0.1"
---

# Qalam Translate (`v0.1` — Minimal Rules)

Only proven rules live here. Do not add stylistic rules unless they win a controlled blind A/B test in `EXPERIMENTS.md`.

## Workflow
1. **Prepare:** `uv run qalam skill prepare <slug> -c <chapter> --workdir <W>`
2. **Read** `<W>/context.md` (filtered characters, gender, glossary) and `<W>/input.txt` (`P001 | source`).
3. **Translate** into `<W>/batch_001.txt` (one line per ID: `P001 | Arabic`). Keep every ID in exact order.
4. **Check:** `uv run qalam skill check <slug> --workdir <W>`
5. **Patch (only if flagged):** Write `<W>/fixes.ndjson` with `["P042", "fixed Arabic"]` lines for flagged IDs only — never rewrite clean paragraphs. For verified false positives, pass `--keep P042@<hash>`.
6. **Finish:** `uv run qalam skill finish <slug> --workdir <W> --out <out.md> [--patch <W>/fixes.ndjson] [--keep ...]`

## 3 Core Principles
1. **Exact 1:1 Fidelity:** Translate every paragraph ID completely — no omissions, additions, or merged lines.
2. **Authentic Literary Arabic:** Write natural Literary Modern Standard Arabic (`فصحى أدبية أصيلة`) free of English calques (*‘Aranjiyyah*), preserving each character's gender and voice from `context.md`.
3. **Surgical Patching Only:** Fix only flagged IDs via `fixes.ndjson`; leave clean paragraphs untouched.
