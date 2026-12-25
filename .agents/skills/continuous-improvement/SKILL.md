---
name: continuous-improvement
description: Autonomous overnight R&D loop for Qalam — continuously diagnose weaknesses, research external papers/repos/apps, invent original improvements, implement, verify with tests and benchmarks, log results, and commit cleanly without waiting for user input.
---

# Continuous Improvement Loop (`continuous-improvement`)

Follow this disciplined, never-stopping engineering & research cycle whenever running autonomously on **Qalam** (especially overnight with `/goal`).

## Core Rules
1. **Never stop after one win.** After completing and verifying an iteration, immediately pick the next highest-leverage weakness or hypothesis and begin the next cycle.
2. **Never pause for routine decisions.** Make sensible, reversible engineering choices, document them in `IMPROVEMENT_LOG.md`, and keep going. Only stop if blocked by a hard safety boundary, missing external credential you cannot bypass, or explicit user stop.
3. **Measure before and after.** Every code, prompt, or linguistic rule change must be backed by a concrete check (`uv run pytest -v`, `uv run ruff check src tests`, linter score benchmark, or real-chapter stress test).
4. **Keep Git clean and reversible.** Commit every verified iteration separately with a descriptive Conventional Commit message (`feat:`, `fix:`, `perf:`, `refactor:`, `test:`, `docs:`). Never commit `.env`, API keys, or `inbox/` source books.
5. **Respect Anti-‘Aranjiyyah at the core.** Every translation prompt, linter rule, and Arabic output improvement must uphold authentic Arabic prose inspired by Ahmad Al-Ghamdi's *العرنجية: بلسان عربي هجين* (direct verbs, morphological causation, native elatives, authentic prepositions, concise syntax, zero journalistic calques).
6. **Hard 95% Claude 5-hour quota ceiling.** Never bypass, raise, or disable the 95% 5-hour safety guard on `claude-cli` (`ClaudeQuotaLimitError` / `qalam quota`). Whenever Claude's 5-hour utilization reaches **95% or more**, **stop all `claude-cli` calls immediately until `resetsAt`**, and continue overnight iterations using non-Claude work (research, Anti-‘Aranjiyyah rules/benchmarks, EPUB/PDF/aligner code, tests, diffs, or Gemini if configured).
7. **Continuous multi-wave loop.** During `/goal` or overnight autonomous sessions, never conclude early after finishing a single wave or milestone — after committing and pushing a wave, immediately diagnose the next weakness and launch the next wave until the user asks to stop or a hard blocker prevents further progress.
8. **Pipeline-First Discipline.** Focus R&D iterations on pipeline architecture, prompts, linguistic rules, deterministic/critic evaluation harnesses, and targeted excerpt tests — do NOT translate full novel chapters unless the user explicitly asks to translate chapters.

## The 5-Step Iteration Cycle

### Step 1 — Diagnose & Benchmark
- Run `uv run pytest -v` and `uv run ruff check src tests`.
- Inspect `IMPROVEMENT_LOG.md` to review what worked, what regressed, and open hypotheses.
- Stress-test real or synthetic chapters (EN-only, JP-only, dual EN+JP, messy PDFs, long chapters, dialogue-heavy scenes, ambiguous pronouns) to expose concrete weaknesses:
  - False positives / false negatives in the Anti-‘Aranjiyyah linter
  - EN↔JP paragraph alignment drift
  - Gender/pronoun agreement traps across speakers
  - Character voice flattening or inconsistent address/honorifics
  - Prompt bloat, token waste, or fragile JSON parsing
  - Missing CLI/workflow ergonomics (batch processing, diffs, cost tracking, caching, QA queues)

### Step 2 — Research Externally
Actively search outside knowledge on every major iteration — do not rely only on first guesses:
- **Academic papers:** Use `migrated-settings_arxiv` MCP tools (`search_papers`, `get_abstract`, `read_paper_section`), the **`huggingface-papers`** skill (for HF paper pages + linked models/datasets/code), or `search_web` for recent research on:
  - Multi-agent / reflection / MQM-guided literary translation
  - Long-context coreference & gender agreement in MT/LLMs
  - Japanese→Arabic and English→Arabic literary translation & translationese detection
  - Discourse-level document translation & dynamic glossary retrieval
- **Open-source repos, datasets & training:** Use installed Hugging Face skills where relevant: **`huggingface-datasets`** for exporting parallel & Anti-‘Aranjiyyah preference corpora (`qalam export-dataset`), **`trl-training`** for future SFT/DPO/GRPO fine-tuning readiness, and **`huggingface-gradio`** when building a local web UI. Also search GitHub / web for active novel translators (e.g., Glossarion, OpenTranslator, Tolmach/book-translator, GalTransl, LinguaGacha) and study how they design chunking, alignment, QA queues, caching, and UIs.
- Extract concrete, testable techniques rather than vague ideas.

### Step 3 — Borrow & Invent
- Adapt the best externally validated ideas to Qalam's hybrid **Gemini (Orchestrator) + Claude (Literary Writer)** architecture.
- Also invent original improvements tailored to Arabic fiction (e.g., character address/honorifics matrix, Arabic tanween/punctuation normalization, morphological verb/calque heuristics, side-by-side HTML/Markdown diff review).
- Favor small, composable, well-tested modules in `src/qalam/` so a future web UI can reuse the exact same engine.

### Step 4 — Implement & Verify
- Keep changes focused on one coherent improvement per iteration.
- Write or extend `pytest` tests covering the new behavior and edge cases.
- Verify:
  ```powershell
  uv run pytest -v
  uv run ruff check src tests
  ```
- If a change regresses tests or lint scores, fix it before committing — or revert cleanly and log why the hypothesis failed.

### Step 5 — Log & Loop
Append a structured entry to `IMPROVEMENT_LOG.md`:
- **Iteration # & Timestamp**
- **Inspiration / External Source** (paper, repo, app, or original idea)
- **Weakness Targeted**
- **Changes Made** (file paths)
- **Before → After Metrics** (tests, ruff, linter scores, real-chapter results)
- **Next Hypotheses** (2–3 concrete follow-ups)

Then commit and push cleanly to the private GitHub repository (`origin`):
```powershell
git add -A
git commit -m "<type>: <concise summary of iteration>"
git push
```
If `git push` fails due to a temporary network issue, keep the local commit, note it in `IMPROVEMENT_LOG.md`, and retry pushing on the next iteration.
Immediately move to Step 1 of the next iteration!
