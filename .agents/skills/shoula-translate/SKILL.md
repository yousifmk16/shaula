---
name: shoula-translate
description: "Lean novel-to-Arabic translation workflow using Shoula's indexed ID|Arabic harness and surgical patching."
metadata:
  version: "0.2"
---

# Shoula Translate (`v0.2` — Proven Rules Only)

Only proven rules live here. Do not add stylistic rules unless they win a controlled blind A/B test in `EXPERIMENTS.md`.

## Workflow
1. **Prepare:** `uv run shoula skill prepare <slug> -c <chapter> --workdir <W> [--brief-model agy-cli:gemini-4-neon-high]`
2. **Read** `<W>/context.md` (filtered characters, gender, glossary) and `<W>/input.txt` (`P001 | source`).
3. **Translate** into `<W>/batch_001.txt` (one line per ID: `P001 | Arabic`). Keep every ID in exact order.
4. **Check:** `uv run shoula skill check <slug> --workdir <W>`
5. **Patch (only if flagged):** Write `<W>/fixes.ndjson` with `["P042", "fixed Arabic"]` lines for flagged IDs only — never rewrite clean paragraphs. For verified false positives, pass `--keep P042@<hash>`.
6. **Finish:** `uv run shoula skill finish <slug> --workdir <W> --out <out.md> [--patch <W>/fixes.ndjson] [--keep ...]`

## Proven Core Principles
1. **Exact 1:1 Fidelity:** Translate every paragraph ID completely — no omissions, additions, or merged lines.
2. **Authentic Literary Arabic:** Write natural Literary Modern Standard Arabic (`فصحى أدبية أصيلة`) free of English calques (*‘Aranjiyyah*), preserving each character's gender and voice from `context.md`.
3. **Surgical Patching Only:** Fix only flagged IDs via `fixes.ndjson`; leave clean paragraphs untouched.
4. **Native Arabic Syntax (Anti-‘Aranjiyyah) *(proven Exp #2, +14.55)*:** Recast English calques into native Arabic syntax — prefer active voice over passive-with-agent (`على يد`/`من قِبل`), never use `حتى` for concessive "even" (use `ولو`/`وإن`), never place `بينما` directly before a verb (use `واو الحال`: `وهو يفعل`), and avoid literal calques such as `كان يُفترض أن`, `أخذ على محمل الجد`, `أخذ نفسًا عميقًا`, `يملك سبيلاً لفعل ذلك`, `بحق الجحيم`, `حرفيًا`, or `لم يكن في أي مكان`.
