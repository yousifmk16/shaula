---
name: continuous-improvement
description: Scientific overnight R&D loop for Shaula — maintain a locked champion baseline, test ONE change at a time on the weighted multi-test ShaulaEval suite, keep only proven wins, revert losses, and resolve rule conflicts via ablation.
---

# Scientific Continuous Improvement Loop (`continuous-improvement`)

This is the **meta-skill** governing autonomous R&D on **Shaula**. Do **not** confuse it with `shaula-translate` (the translator skill being improved).

## Core Laws
1. **Locked Champion Baseline:** Always compare against the current locked champion baseline (`.agents/skills/shaula-translate/SKILL.md` + harness/code + its saved `ShaulaEval` report).
2. **One Hypothesis Per Experiment:** Change **one** thing per test — a single rule in `SKILL.md`, a prompt tweak, a deterministic guard, or a code change (sourced from external papers/repos or our own failure analysis).
3. **Never Accept Without Proof (Keep-or-Scrap):**
   - Measure every candidate on `shaula eval-skill` (**Weighted Multi-Test Suite** — NO BLEU, NO chrF++!):
     - **Layer 1 — Deterministic Hard Gate** (`1:1` IDs, `0` leaks, `0` unbalanced quotes, `0` gender mismatches, `0` duplicates, healthy AR/EN ratio)
     - **GEMBA-MQM Error Spans (`35%`)** — WMT24/25 severity scoring (`Critical -25`, `Major -5`, `Minor -1`)
     - **Position-Swapped Blind Pairwise (`30%`)** — `A/B` + `B/A` (must win `2-0`; `1-1` = tie/noise)
     - **LiTransProQA Literary Diagnostics (`20%`)** — slice-specific voice, idiom, nuance, and gender QA
     - **Shaula Arabic Craft & Anti-‘Aranjiyyah v3 (`15%`)** — custom calques/1k + stylometrics
   - **Promote** ONLY if: Hard Gate passes on all slices, Weighted Composite `Δ ≥ +1.5`, Pairwise Win Rate `≥ 60%`, and **no single axis regresses `> 3.0`**.
   - **Scrap/Revert immediately** (`git checkout -- ...`) if it loses, ties, or regresses any axis — log rejected hypotheses in `EXPERIMENTS.md` so we never repeat dead ends.
   - **Multi-Try Policy for New Engines/Ideas (2–3 Distinct Tries):** When testing a genuinely promising new engine or architectural idea, allow **up to 2–3 distinct implementation attempts** if Attempt 1 fails due to prompting, framing, or tuning issues. Promote immediately on a passing win; scrap and revert cleanly only if all 2–3 tries still fail.
4. **Conflict Resolution & Pruning (Ablation):** Whenever two rules `A` and `B` conflict (or every ~5 promoted wins), run a 3-way ablation: `Both (A+B)` vs `Without A` vs `Without B` and keep only the cleanest winner.
5. **Overfitting Guard (Frozen Held-Out Suite):** Never inspect or craft rules for `heldout` slices; run `--suite heldout` every ~3 promoted wins to confirm real generalization.
6. **Hard Bans & Operational Guards:**
   - **NEVER use BLEU or chrF++** (they punish authentic Arabic literary transcreation).
   - **Hard 95% Claude 5-hour quota ceiling.** Halt `claude-cli` immediately at ≥ 95% until `resetsAt`, continuing with offline or Gemini 4 Neon R&D.
   - **Pipeline-First Discipline.** Do not translate full novel chapters unless explicitly asked.
7. **Continuous Multi-Wave Loop:** During `/goal` or overnight sessions, keep looping: diagnose → research → mutate 1 thing → run `shaula eval-skill` → keep or revert → log in `EXPERIMENTS.md` & `IMPROVEMENT_LOG.md` → commit & push → next experiment.

## Iteration Cycle
1. **Pick 1 Failure Mode** from the champion's lowest `GEMBA-MQM` error category or `LiTransProQA` question (or external research via `search_web` / `migrated-settings_arxiv`).
2. **Formulate 1 Hypothesis** (minimal change to `SKILL.md`, prompt, or code).
3. **Run `shaula eval-skill`** comparing candidate vs locked champion baseline.
4. **Keep or Revert:**
   - **PASS:** Record metrics in `EXPERIMENTS.md`, update champion baseline reference, `uv run ruff check src tests`, `uv run pytest -q`, commit & `git push origin master`.
   - **FAIL:** Revert candidate changes cleanly (`git checkout -- ...`), record why it failed in `EXPERIMENTS.md`, commit only the log update if useful, and move to the next hypothesis.
5. **Periodically Check Held-Out & Prune:** Every 3 wins run `--suite heldout`; every 5 wins run leave-one-out conflict ablation.
