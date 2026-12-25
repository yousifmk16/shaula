# Qalam Continuous Improvement Log

Tracks every autonomous R&D iteration following `.agents/skills/continuous-improvement/SKILL.md`.

---

## Iteration 0 — Initial Baseline (`v0.1.0`)
- **Date:** 2026-12-25
- **Summary:** Built initial hybrid Gemini (Orchestrator) + Claude (Literary Writer) CLI pipeline (`qalam`) with multi-provider support (`gemini`, `anthropic`, `openrouter`, `openai`, `ollama`, `mock`), Anti-‘Aranjiyyah YAML rulebook & deterministic linter, 3 tone presets, Markdown/HTML/EPUB 3 RTL exporters, and pre-seeded `projects/rezero-arc7/` starter project.
- **Metrics:**
  - `pytest`: 13/13 passed (0.55s)
  - `ruff`: not yet installed
  - Live API keys: not yet configured in `.env`
  - Real Arc 7 sources: JP Chapter 1 fetched cleanly from Syosetsu (`19,960` chars); WCT shut down so EN PDF (`[WN] ReZero Arc 7 (Dark).pdf`) supplied by user.
- **Open Weaknesses / Next Hypotheses:**
  1. No PDF chapter importer yet (`import-pdf`).
  2. Pipeline currently requires `source_en.txt` and cannot run JP-only (`JP → AR`).
  3. EN↔JP alignment is naive proportional indexing; real chapters need smart scene/paragraph/marker (`△▼△▼△▼△`) alignment.
  4. Anti-‘Aranjiyyah linter can be expanded with more Ahmad Al-Ghamdi rules, morphological patterns, Arabic punctuation/typography checks, and a golden benchmark corpus.
  5. Missing cost/token tracker, response caching, batch multi-chapter runner, and side-by-side draft vs. final QA diff report.
