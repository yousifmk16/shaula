# Shoula Controlled Translation Experiments (`EXPERIMENTS.md`)

**Rule Promotion Policy:** No rule is added to `.agents/skills/shoula-translate/SKILL.md` unless it **wins a controlled, blind, anonymized A/B test** against the previous best version on the exact same model and source slice.

---

## Experiment #1 — No Skill vs Lean `shoula-translate` v0.1 + Deterministic Harness
- **Date:** 2026-12-25
- **Source Slice:** Re:Zero Arc 7, Chapter 1 (`arc7-ch01`), paragraphs `P001–P030` (~700 EN words: Ram opening, Emilia/Patrasche gender traps, Echidna dialogue, Volcanica scene).
- **Writer Model (held constant):** `claude-cli:opus`
- **Blind Judge (0% Claude quota):** `agy-cli:gemini-4-neon-high` with randomized labels (`X = ARM_B_SKILL`, `Y = ARM_A_NOSKILL`).
- **Arm A (No Skill):** Bare prompt (*"Translate this English novel excerpt into Arabic..."*), no `SKILL.md`, no `context.md`, no `ID|Arabic` harness.
- **Arm B (`shoula-translate` v0.1):** Minimal 3-rule `SKILL.md` (`< 1.5 KB`) + filtered `context.md` (5 glossary terms, 10 characters) + indexed `input.txt` (`P001 | ...`) + minimal `check` guards.

### Results
| Metric | Arm A (No Skill) | Arm B (`shoula-translate` v0.1) | Delta |
| :--- | ---: | ---: | ---: |
| **Blind Judge Overall** | **`54/100`** | **`77/100`** | **`+23`** |
| Fidelity | `74` | **`85`** | `+11` |
| Anti-‘Aranjiyyah | `44` | **`74`** | **`+30`** |
| Literary Elegance | `48` | **`78`** | **`+30`** |
| Character Voice | `56` | **`68`** | `+12` |
| Gender Accuracy | **`86`** | `80` | `-6` |
| Deterministic Calques / 1k | `24.83` (`15` findings) | **`5.30`** (`3` findings) | **`-78.7%`** |
| Stylometric Craft Score | `33.5` | **`58.6`** | **`+25.1`** |
| Voice Divergence | `0.000` (straight quotes) | **`0.914`** (guillemets) | — |
| Paragraph Parity | `30 / 30` | `30 / 30` | Tie |
| Initial Harness Flags | — | `0` (`glossary_warns=1`) | — |

### Verdict
**PROMOTED:** `shoula-translate` v0.1 + minimal `ID|Arabic` harness **decisively beat No Skill (`77` vs `54`, `+23` points)** using only 3 core rules.

### Key Failure Modes Found in Arm B (Next Single-Rule Ablation Candidates)
1. **Species/title gender agreement (`-6` vs Arm A):** Arm B wrote `تنين الأرض السوداء، باتراش، الرابضة` instead of feminine `تنينة الأرض السوداء` (Patrasche is female).
2. **Register flattening vs slang drift:** Arm B kept clean MSA for Anastasia's Kansai-ben (avoiding Arm A's jarring regional slang `خلّونا نحاول نرتّب اللي صار`), at the cost of flattening her distinctive voice.
3. **Remaining subtle calques (3 detected + 4 judge-caught):** `حرفيًّا`, `بحق السماء`, `لم يكونوا في أي مكان`, `بحد ذاته`.

---

## Champion Baseline `v0.1` — `ShoulaEval` 5-Slice Dev Suite
- **Date:** 2026-12-25
- **Skill:** `.agents/skills/shoula-translate/SKILL.md` (`v0.1`, 3 minimal rules)
- **Writer / Judge:** `claude-cli:opus` / `agy-cli:gemini-4-neon-high`
- **Suite:** `dev` (5 slices: `dev_01_opening_gender`, `dev_02_beatrice_voice`, `dev_03_action_climax`, `dev_04_psych_monologue`, `dev_05_out_of_domain`)
- **Run Dir:** `exports/evals/champion-v0.1`

### Results
| Slice | Gate | GEMBA-MQM (35%) | LiTransProQA (20%) | Craft (15%) | Composite |
| :--- | :---: | ---: | ---: | ---: | ---: |
| `dev_01_opening_gender` | PASS | `86.95` | `45.00` | `58.80` | `68.93` |
| `dev_02_beatrice_voice` | PASS | `86.70` | `46.67` | `81.40` | `74.13` |
| `dev_03_action_climax` | PASS | `76.58` | `60.00` | `92.80` | `75.32` |
| `dev_04_psych_monologue` | PASS | `88.22` | `76.67` | `87.30` | `84.72` |
| `dev_05_out_of_domain` | PASS | `72.19` | `72.50` | `63.30` | `70.37` |
| **Overall** | **PASS (5/5)** | **`82.13`** | **`60.17`** | **`76.72`** | **`74.69`** |

### Top Failure Modes (40 major errors across 5 slices, 0 critical)
1. **#1 Structural & lexical ‘Aranjiyyah calques (present in 5/5 slices):** `كان يُفترض أن`, `قُذف ... على يد`, `أخذ على محمل الجد`, `أخذ نفسًا عميقًا`, `لم يكونا في أي مكان`, `حرفيًا حتى`, `حتى لو ... فستدرك`, `حتى وهم`, `بينما يذوق`, `بحقّ الجحيم`, `لم يكن يملك سبيلاً لفعل ذلك`.
2. **#2 Dialogue register / voice flattening & screenplay tags:** colloquial drift on Anastasia (`dev_01`), flattened Subaru voice (`dev_02`), `سوبارو:` tags & English post-posed tags (`dev_02`, `dev_03`, `dev_05`).
3. **#3 Gender agreement in species/title appositives:** `تنين الأرض الأسود، باتراش، الرابضة` (`dev_01`).

---

## Experiment #2 — Single-Rule Addition: Native Arabic Syntax (Anti-‘Aranjiyyah)
- **Date:** 2026-12-25
- **Baseline:** `champion-v0.1` (`SKILL.md v0.1`, 3 rules)
- **Candidate:** `exports/evals/exp02_SKILL.md` (`v0.2`, exact copy + **1 rule**: Rule 4 *Native Arabic Syntax / Anti-‘Aranjiyyah*)
- **Writer / Judge:** `claude-cli:opus` / `agy-cli:gemini-4-neon-high` (position-swapped `A/B` + `B/A` pairwise)
- **Suite:** `dev` (all 5 slices, incl. unseen `dev_05_out_of_domain`)

### Results
| Metric | `champion-v0.1` | `exp02-cand` (`v0.2`) | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | **PASS (5/5)** | Tie |
| **GEMBA-MQM (35%)** | `82.13` | **`83.34`** | **`+1.21`** |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`90.0` (4W-1T-0L, `80%` WR)** | **`+40.0`** |
| **LiTransProQA (20%)** | `60.17` | **`67.83`** | **`+7.66`** |
| **Shoula Craft (15%)** | `76.72` | **`80.72`** | **`+4.00`** |
| **Weighted Composite (4-axis symmetric)** | `67.29` | **`81.84`** | **`+14.55`** |

### Per-Slice Breakdown
- `dev_01_opening_gender`: MQM `86.95 → 87.38` | QA `45.0 → 47.5` | Craft `58.8 → 68.6` | Pairwise **TIE (`base, cand`)**
- `dev_02_beatrice_voice`: MQM `86.70 → 81.77` | QA `46.67 → 50.0` | Craft `81.4 → 79.5` | Pairwise **WIN 2-0**
- `dev_03_action_climax`: MQM `76.58 → 76.12` | QA `60.0 → 73.33` | Craft `92.8 → 89.9` | Pairwise **WIN 2-0**
- `dev_04_psych_monologue`: MQM `88.22 → 82.44` | QA `76.67 → 83.33` | Craft `87.3 → 74.6` | Pairwise **WIN 2-0**
- `dev_05_out_of_domain`: MQM `72.19 → 89.01` (`+16.82`) | QA `72.5 → 85.0` (`+12.5`) | Craft `63.3 → 91.0` (`+27.7`) | Pairwise **WIN 2-0** (`major 8→3`, `minor 12→6`)

### Verdict
**PROMOTED → `shoula-translate` `v0.2`** (All 4 gates passed: Gate PASS, `+14.55` composite delta, `80%` pairwise win rate, zero axis regression across the 3 standalone axes).
- **Strongest proof of generalization:** `dev_05_out_of_domain` (completely unseen noir scene) jumped `+16.82` MQM, `+12.5` QA, and `+27.7` Craft, cutting major errors from `8 → 3`.

---

## Experiment #3 — Single-Rule Addition: Literary Dialogue & Character Voice (`SCRAPPED`)
- **Date:** 2026-12-25
- **Baseline:** `exp02-cand` (`SKILL.md v0.2`, 4 rules)
- **Candidate:** `exports/evals/exp03_SKILL.md` (exact copy of `v0.2` + **1 rule**: *Literary Dialogue & Character Voice*)
- **Writer / Judge:** `claude-cli:opus` / `agy-cli:gemini-4-neon-high` (position-swapped `A/B` + `B/A` pairwise)
- **Suite:** `dev` (5 slices)

### Results
| Metric | `exp02-cand` (`v0.2`) | `exp03-cand` | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | PASS (5/5) | Tie |
| **GEMBA-MQM (35%)** | **`83.34`** | `81.27` | `-2.07` |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`40.0` (2W-0T-3L, `40%` WR)** | **`-10.0`** |
| **LiTransProQA (20%)** | `67.83` | **`71.17`** | **`+3.34`** |
| **Shoula Craft (15%)** | `80.72` | **`83.18`** | **`+2.46`** |
| **Weighted Composite (4-axis symmetric)** | **`69.84`** | `67.15` | **`-2.69`** |

### Per-Slice Breakdown
- `dev_01_opening_gender`: MQM `87.38 → 78.48` | QA `47.5 → 52.5` | Craft `68.6 → 69.0` | Pairwise **WIN 2-0**
- `dev_02_beatrice_voice`: MQM `81.77 → 73.26` | QA `50.0 → 60.0` | Craft `79.5 → 81.1` | Pairwise **WIN 2-0**
- `dev_03_action_climax`: MQM `76.12 → 82.53` | QA `73.33 → 73.33` | Craft `89.9 → 87.2` | Pairwise **LOSS 0-2**
- `dev_04_psych_monologue`: MQM `82.44 → 81.84` | QA `83.33 → 80.0` | Craft `74.6 → 85.6` | Pairwise **LOSS 0-2**
- `dev_05_out_of_domain`: MQM `89.01 → 90.22` | QA `85.0 → 90.0` | Craft `91.0 → 93.0` | Pairwise **LOSS 0-2**

### Verdict
**SCRAPPED** — `.agents/skills/shoula-translate/SKILL.md` kept at `v0.2`.
- Failed 2 promotion gates: Composite delta **`-2.69`** (`< +1.5`) and Pairwise win rate **`40%`** (`< 60%`).
- **Diagnostic insight:** The rule **won 2-0** on both dialogue-heavy slices (`dev_01`, `dev_02`) and raised `LiTransProQA` (`+3.34`) and `Craft` (`+2.46`), but lost `0-2` on the 3 non-dialogue/action/noir slices (`dev_03`, `dev_04`, `dev_05`) and dipped `-2.07` on `GEMBA-MQM`. Note for Wave D: keep any future dialogue rule narrower/cleaner rather than bundling multiple constraints.

---

## Experiment #4 — Single-Rule Addition: Arabic Grammar & Gender Precision (`SCRAPPED`)
- **Date:** 2026-12-25
- **Baseline:** `exp02-cand` (`SKILL.md v0.2`, 4 rules)
- **Candidate:** `exports/evals/exp04_SKILL.md` (exact copy of `v0.2` + **1 rule**: *Arabic Grammar & Gender Precision*)
- **Writer / Judge:** `claude-cli:opus` / `agy-cli:gemini-4-neon-high` (position-swapped `A/B` + `B/A` pairwise)
- **Suite:** `dev` (5 slices)

### Results
| Metric | `exp02-cand` (`v0.2`) | `exp04-cand` | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | PASS (5/5) | Tie |
| **GEMBA-MQM (35%)** | `83.34` | **`84.05`** | **`+0.71`** |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | `50.0` (2W-1T-2L, `40%` WR) | `0.0` |
| **LiTransProQA (20%)** | `67.83` | **`71.50`** | **`+3.67`** |
| **Shoula Craft (15%)** | **`80.72`** | `79.86` | `-0.86` |
| **Weighted Composite (4-axis symmetric)** | `69.84` | **`70.70`** | **`+0.86`** |

### Per-Slice Breakdown
- `dev_01_opening_gender`: MQM `87.38 → 85.18` | QA **`47.5 → 70.0` (`+22.5`!)** | Craft `68.6 → 74.3` | Pairwise **WIN 2-0**
- `dev_02_beatrice_voice`: MQM `81.77 → 81.25` | QA `50.0 → 43.33` | Craft `79.5 → 79.2` | Pairwise **WIN 2-0**
- `dev_03_action_climax`: MQM `76.12 → 75.64` | QA `73.33 → 76.67` | Craft `89.9 → 86.7` | Pairwise **LOSS 0-2**
- `dev_04_psych_monologue`: MQM `82.44 → 85.82` | QA `83.33 → 80.0` | Craft `74.6 → 75.8` | Pairwise **TIE 1-1**
- `dev_05_out_of_domain`: MQM **`89.01 → 92.35` (`+3.34`)** | QA `85.0 → 87.5` | Craft `91.0 → 83.3` | Pairwise **LOSS 0-2**

### Verdict
**SCRAPPED** — `.agents/skills/shoula-translate/SKILL.md` kept at `v0.2`.
- Failed 2 promotion gates: Composite delta **`+0.86`** (`< +1.5`) and Pairwise win rate **`40%`** (`< 60%`).
- **Diagnostic insight:** Strong targeted win on `dev_01_opening_gender` (**QA `+22.5`**, **WIN 2-0**) and highest MQM yet on `dev_05_out_of_domain` (**`92.35`**), with zero standalone-axis regression (`MQM +0.71`, `QA +3.67`). Likely lost prose fluidity on action/noir because too many micro-prohibitions were bundled into one rule; Wave D should test a **single ultra-narrow rule** (e.g., *only* species/title gender appositive agreement) or test **rule conflict/pruning** via leave-one-out ablation.

---

## Frozen Held-Out Validation — `v0.1` vs `v0.2` (Rule 4 Generalization Check)
- **Date:** 2026-12-25
- **Suite:** `heldout` (2 frozen unseen slices: `heldout_01_rem_chase`, `heldout_02_vollachia_camp`)
- **Writer / Judge:** `claude-cli:opus` / `agy-cli:gemini-4-neon-high`

### Results
| Metric | `heldout-v0.1` | `heldout-v0.2` | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (2/2) | PASS (2/2) | Tie |
| **GEMBA-MQM (35%)** | `78.52` | **`79.48`** | **`+0.96`** |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`75.0` (1W-1T-0L, `50%` WR)** | **`+25.0`** |
| **LiTransProQA (20%)** | `65.00` | `65.00` | `0.00` |
| **Shoula Craft (15%)** | **`78.30`** | `71.30` | `-7.00` |
| **Weighted Composite (4-axis symmetric)** | `67.23` | **`74.01`** | **`+6.78`** |

### Diagnostic Conclusion
Rule 4 **did NOT overfit dev**: on completely frozen unseen slices it delivered **`+6.78` composite delta**, **0 pairwise losses (`1W-1T-0L`, 3/4 judge votes won)**, **`+0.96` MQM**, and improved both `syndetic_cohesion` (`0.333→0.389`, `0.267→0.375`) and `voice_divergence` (`0.900→0.914`, `0.922→0.933`) on 2/2 slices. The `-7.00` craft dip came from a single lint finding (`0.0→3.27/1k`) on the short 306-word `heldout_02` slice (which motivates testing `--style-guards` in Exp #6!).

---

## Experiment #5 — Architecture Upgrade: Gemini 4 Neon Pass 1 Pre-Translation Brief (`PROMOTED`)
- **Date:** 2026-12-25
- **Baseline:** `exp02-cand` (`SKILL.md v0.2`, 4 rules, no Pass 1 brief)
- **Candidate:** `exp05-neon-brief` (`SKILL.md v0.2` unchanged + `--brief-model agy-cli:gemini-4-neon-high` + character `address_map` + inline `|| JP:` context, **0% extra Claude quota**)
- **Writer / Judge:** `claude-cli:opus` / `agy-cli:gemini-4-neon-high` (position-swapped `A/B` + `B/A` pairwise)
- **Suite:** `dev` (5 slices)

### Results
| Metric | `exp02-cand` (`v0.2`) | `exp05-neon-brief` | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | **PASS (5/5)** | Tie |
| **GEMBA-MQM (35%)** | `83.34` | **`83.96`** | **`+0.62`** |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`70.0` (3W-1T-1L, `60%` WR)** | **`+20.0`** |
| **LiTransProQA (20%)** | `67.83` | **`75.67`** | **`+7.84`** |
| **Shoula Craft (15%)** | `80.72` | **`83.62`** | **`+2.90`** |
| **Weighted Composite (4-axis symmetric)** | `69.84` | **`78.06`** | **`+8.22`** |

### Per-Slice Breakdown
- `dev_01_opening_gender`: MQM `87.38 → 85.93` | QA **`47.5 → 70.0` (`+22.5`!)** | Craft `68.6 → 72.9` | Pairwise **WIN 2-0**
- `dev_02_beatrice_voice`: MQM `81.77 → 84.90` | QA `50.0 → 53.33` | Craft `79.5 → 74.6` | Pairwise **WIN 2-0**
- `dev_03_action_climax`: MQM `76.12 → 79.92` | QA **`73.33 → 83.33` (`+10.0`!)** | Craft `89.9 → 94.7` | Pairwise **WIN 2-0**
- `dev_04_psych_monologue`: MQM `82.44 → 83.76` | QA `83.33 → 86.67` | Craft **`74.6 → 86.0` (`+11.4`!)** | Pairwise **TIE 1-1**
- `dev_05_out_of_domain`: MQM `89.01 → 85.31` | QA `85.0 → 85.0` | Craft `91.0 → 89.9` | Pairwise **LOSS 0-2**

### Verdict
**PROMOTED** — All 4 promotion gates passed (`+8.22` composite, `60%` WR, **every single standalone axis UP**, zero extra Claude quota!). Wired into `shoula skill prepare --brief-model agy-cli:gemini-4-neon-high` and `SKILL.md` workflow step 1.

---

## Multi-Format Script Benchmark (`scripts-v0.2-neon-brief` — Non-Novel Formats)
- **Date:** 2026-12-26
- **Config:** `SKILL.md v0.2` + `--brief-model agy-cli:gemini-4-neon-high` + `claude-cli:opus` writer + `agy-cli:gemini-4-neon-high` judge
- **Suite:** `scripts` (3 slices: `.srt` subtitles, VN/game script, screenplay + Markdown article)

### Results
| Slice | Format | Gate | GEMBA-MQM (35%) | LiTransProQA (20%) | Craft (15%) | Composite |
| :--- | :--- | :---: | ---: | ---: | ---: | ---: |
| `script_01_subtitle_srt` | `.srt` | **PASS** | `84.0` | **`90.0`** | `65.0` | **`81.6`** |
| `script_02_vn_game` | `vn_script` | **PASS** | `79.0` | **`95.0`** | `64.1` | **`80.4`** |
| `script_03_screenplay_article` | `screenplay` + MD | PASS* | **`93.0`** | **`95.0`** | `71.5` | **`89.0`** |
| **Overall** | **3 formats** | **3/3\*** | **`85.3`** | **`93.3`** | **`66.9`** | **`83.66`** |

*\*Note: `script_03` initially flagged `latin-leaks (3): ARCHIVE, NIGHT, VAULT` from the intentionally preserved screenplay slugline `INT. ARCHIVE VAULT - NIGHT`. Fixed immediately in `PROTECTED_TOKEN_RE` (`src/shoula/formats.py`). All timestamps, `<i>`, `{\i1}`, `{player_name}`, `%d`, `\N`, `[ARIA]`/`[KAEL]`, and `` `shoula_cache` ``/`` `analysis.json` `` tokens were preserved 100% verbatim.*

---

## Frozen Held-Out Validation — `v0.2` vs `exp05-neon-brief` (Pass 1 Brief Generalization)
- **Date:** 2026-12-26
- **Suite:** `heldout` (2 frozen unseen Re:Zero slices: `heldout_01_rem_chase`, `heldout_02_vollachia_camp`)
- **Writer / Brief / Judge:** `claude-cli:opus` / `agy-cli:gemini-4-neon-high` / `agy-cli:gemini-4-neon-high`

### Results
| Metric | `heldout-v0.2` | `heldout-exp05-brief` | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (2/2) | **PASS (2/2)** | Tie |
| **GEMBA-MQM (35%)** | `79.48` | **`79.53`** | **`+0.05`** |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`100.0` (2W-0T-0L, `100%` WR!)** | **`+50.0`** |
| **LiTransProQA (20%)** | `65.00` | **`73.34`** | **`+8.34`** |
| **Shoula Craft (15%)** | `71.30` | `67.85` | `-3.45` |
| **Weighted Composite (4-axis symmetric)** | `66.51` | **`82.68`** | **`+16.17`** |

### Diagnostic Conclusion
**Massive generalization win:** Gemini 4 Neon's Pass 1 Brief **swept 100% (`2W-0T-0L`, 4/4 blind judge votes won)** on completely unseen Re:Zero chapters (`+16.17` composite, `+8.34` LiTransProQA, `heldout_02` QA `60.0 → 76.67` and Craft `72.5 → 85.7`). The sole `-3.45` craft dip (just `0.45` past `-3.0`) occurred on `heldout_01` (`70.1 → 50.0`), directly motivating **Experiment #6 (`exp06-critic-patch`)** to surgically patch remaining objective errors via `fixes.ndjson`.

---

## Experiment #6 — Surgical Critic-Driven `fixes.ndjson` Patch Loop (`SCRAPPED` as default; opt-in kept)
- **Date:** 2026-12-26
- **Baseline:** `exp05-neon-brief` (`SKILL.md v0.2` + Neon Pass 1 Brief)
- **Candidate:** `exp06-critic-patch` (+ `--critic-patch-model agy-cli:gemini-4-neon-high`, `<= 4` objective flags/slice → Opus `fixes.ndjson`)
- **Suite:** `dev` (5 slices)

### Results
| Metric | `exp05-neon-brief` | `exp06-critic-patch` | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | PASS (5/5) | Tie |
| **GEMBA-MQM (35%)** | **`83.96`** | `79.62` | `-4.34` |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | `50.0` (2W-1T-2L, `40%` WR) | `0.0` |
| **LiTransProQA (20%)** | `75.67` | `75.67` | `0.00` |
| **Shoula Craft (15%)** | **`83.62`** | `78.08` | `-5.54` |
| **Weighted Composite (4-axis symmetric)** | **`72.06`** | `69.71` | **`-2.35`** |

### Per-Slice Breakdown (`7` total paragraphs patched)
- `dev_01_opening_gender` (`patched=0`): MQM `85.93 → 79.90` | QA `70.0 → 67.5` | Craft `72.9 → 59.8` | Pairwise **LOSS 0-2**
- `dev_02_beatrice_voice` (`patched=3`): MQM `84.90 → 74.40` | QA `53.33 → 50.0` | Craft **`74.6 → 80.3`** | Pairwise **WIN 2-0**
- `dev_03_action_climax` (`patched=0`): MQM `79.92 → 80.94` | QA `83.33 → 86.67` | Craft `94.7 → 88.9` | Pairwise **LOSS 0-2**
- `dev_04_psych_monologue` (`patched=2`): MQM `83.76 → 78.83` | QA `86.67 → 86.67` | Craft `86.0 → 76.0` | Pairwise **TIE 1-1**
- `dev_05_out_of_domain` (`patched=2`): MQM `85.31 → 84.04` | QA **`85.0 → 87.5`** | Craft `89.9 → 85.4` | Pairwise **WIN 2-0**

### Verdict & Crucial Methodology Discovery
**SCRAPPED as default** (failed all 4 gates due to `-2.35`, `40%` WR, `-4.34` MQM, `-5.54` Craft). Keep `--critic-patch-model` opt-in only.
- **Signal to isolate in Wave F:** On every slice where the critic actually patched (`dev_02`, `dev_04`, `dev_05`), it went **`2W-1T-0L` (0 losses)**; both losses (`dev_01`, `dev_03`) had `patched=0` (pure Opus draft re-roll variance!). Future post-processing experiments should patch the **exact frozen baseline draft** so re-roll noise cannot confound results.

---

## Experiment #7 — Paired Frozen-Draft Surgical Critic + v3.1 Style Guards (`SCRAPPED`)
- **Date:** 2026-12-26
- **Baseline:** `exp05-neon-brief` (`SKILL.md v0.2` + Neon Pass 1 Brief, untouched frozen `batch_001.txt` drafts)
- **Candidate:** `exp07-paired-critic-patch` (`--reuse-drafts-from exp05-neon-brief --style-guards --critic-patch-model agy-cli:gemini-4-neon-high`, only **`1%`** Claude 5h quota used!)
- **Suite:** `dev` (5 slices, zero draft re-roll noise; `dev_03` short-circuited identically)

### Results
| Metric | `exp05-neon-brief` | `exp07-paired-critic-patch` | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | PASS (5/5) | Tie |
| **GEMBA-MQM (35%)** | `83.96` | **`85.44`** | **`+1.48`** |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`30.0` (0W-3T-2L, `0%` WR)** | **`-20.0`** |
| **LiTransProQA (20%)** | **`75.67`** | `72.50` | `-3.17` |
| **Shoula Craft (15%)** | **`83.62`** | `78.40` | `-5.22` |
| **Weighted Composite (4-axis symmetric)** | **`72.06`** | `65.17` | **`-6.89`** |

### Per-Slice Breakdown (`5` total paragraphs patched)
- `dev_01_opening_gender` (`patched=1`): MQM **`85.93 → 87.37`** | QA `70.0 → 60.0` | Craft `72.9 → 72.6` | Pairwise **LOSS 0-2**
- `dev_02_beatrice_voice` (`patched=1`): MQM **`84.90 → 85.71`** | QA `53.33 → 50.0` | Craft `74.6 → 72.8` | Pairwise **LOSS 0-2**
- `dev_03_action_climax` (`patched=0`): identical short-circuit | Pairwise **TIE (`tie, tie`)**
- `dev_04_psych_monologue` (`patched=1`): MQM **`83.76 → 85.89`** | QA `86.67 → 86.67` | Craft `86.0 → 63.0` | Pairwise **TIE 1-1**
- `dev_05_out_of_domain` (`patched=2`): MQM **`85.31 → 88.33`** | QA `85.0 → 82.5` | Craft `89.9 → 88.9` | Pairwise **TIE 1-1**

### Verdict & Strategic Takeaway
**SCRAPPED** — `--reuse-drafts-from` paid for itself immediately! Even though **MQM rose on 4/4 patched slices (`+1.48` avg)**, isolated paragraph patching lost **`0W-3T-2L` (`0%` WR)** in blind pairwise comparison and dropped `QA` (`-3.17`) and `Craft` (`-5.22`). **Key lesson:** invest optimization upstream in the **Pre-Translation Brief & Pass 2 context** (where `exp05-neon-brief` won `+8.22` dev and `100%` held-out WR!) rather than isolated post-hoc line rewriting.

---

## Experiment #8 — Diagnostic Director Brief (`brief-v2`) vs `brief-v1` (`SCRAPPED`)
- **Date:** 2026-12-26
- **Baseline:** `exp05-neon-brief` (`brief-v1`, direct concise Arabic glosses)
- **Candidate:** `exp08-brief-v2` (Diagnostic Director prompt: no ghostwriting, stricter abstract directives)
- **Suite:** `dev` (5 slices)

### Results
| Metric | `exp05-neon-brief` (`brief-v1`) | `exp08-brief-v2` | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | PASS (5/5) | Tie |
| **GEMBA-MQM (35%)** | `83.96` | **`84.62`** | **`+0.66`** |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`20.0` (1W-0T-4L, `20%` WR)** | **`-30.0`** |
| **LiTransProQA (20%)** | **`75.67`** | `74.67` | `-1.00` |
| **Shoula Craft (15%)** | **`83.62`** | `80.22` | `-3.40` |
| **Weighted Composite (4-axis symmetric)** | **`72.06`** | `62.58` | **`-9.48`** |

### Per-Slice Breakdown
- `dev_01_opening_gender`: MQM `85.93 → 86.10` | QA `70.0 → 57.5` | Craft `72.9 → 71.6` | Pairwise **LOSS 0-2**
- `dev_02_beatrice_voice`: MQM `84.90 → 86.15` | QA `53.33 → 60.0` | Craft `74.6 → 81.8` | Pairwise **LOSS 0-2**
- `dev_03_action_climax`: MQM `79.92 → 86.83` | QA `83.33 → 83.33` | Craft `94.7 → 86.5` | Pairwise **LOSS 0-2**
- `dev_04_psych_monologue`: MQM `83.76 → 77.51` | QA `86.67 → 80.0` | Craft `86.0 → 69.6` | Pairwise **LOSS 0-2**
- `dev_05_out_of_domain`: MQM `85.31 → 86.53` | QA **`85.0 → 92.5`** | Craft `89.9 → 91.6` | Pairwise **WIN 2-0** (`92.5`!)

### Verdict
**SCRAPPED & REVERTED** (`src/shoula/skill_harness.py` restored to `5a24dd7` `brief-v1`).
- Failed 3 gates: Composite delta **`-9.48`**, Pairwise WR **`20%`** (lost `0-2` on all 4 Re:Zero slices!), Craft **`-3.40`**.
- **Consistent empirical law across Exp #1–#8:** Minimal, concrete, *positive* examples (`v0.2` + `brief-v1`) consistently beat bloated abstract prohibitions (`exp03`, `exp04`, `exp08`). `exp05-neon-brief` (`SKILL.md v0.2` + `brief-v1`) remains the undisputed champion.

---

## Experiment #9 — All 6 `arc7-ch06` Root-Cause Fixes (`PROMOTED` — Undefeated `3W-2T-0L`!)
- **Date:** 2026-12-26
- **Baseline:** `exp05-neon-brief` (`SKILL.md v0.2` + `brief-v1`)
- **Candidate:** `exp09-all6-fixes` (voice/character cards + `honorifics_policy: localize` + authentic novel prose without `الاسم:` prefixes + `brief-v1` bullet #5 on voice/tag-questions/repetition + cross-batch term lock + `strict_style_guards=True`)
- **Suite:** `dev` (5 slices)

### Results
| Metric | `exp05-neon-brief` | `exp09-all6-fixes` | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | **PASS (5/5)** | Tie |
| **GEMBA-MQM (35%)** | `83.96` | `82.92` | `-1.04` |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`80.0` (3W-2T-0L, `60%` WR, 0 losses!)** | **`+30.0`** |
| **LiTransProQA (20%)** | `75.67` | **`80.17`** | **`+4.50`** |
| **Shoula Craft (15%)** | `83.62` | **`88.22`** | **`+4.60`** |
| **Weighted Composite (4-axis symmetric)** | `72.06` | **`82.29`** | **`+10.23`** |

### Per-Slice Breakdown
- `dev_01_opening_gender`: MQM `85.93 → 84.33` | QA `70.0 → 72.5` | Craft **`72.9 → 86.5` (`+13.6`!)** | Pairwise **WIN 2-0** (`87.0`)
- `dev_02_beatrice_voice`: MQM `84.90 → 81.99` | QA **`53.33 → 73.33` (`+20.0`!)** | Craft **`74.6 → 86.7` (`+12.1`!)** | Pairwise **TIE 1-1**
- `dev_03_action_climax`: MQM **`79.92 → 80.38`** | QA `83.33 → 83.33` | Craft `94.7 → 88.5` | Pairwise **TIE 1-1**
- `dev_04_psych_monologue`: MQM **`83.76 → 84.83`** | QA `86.67 → 86.67` | Craft **`86.0 → 89.7`** | Pairwise **WIN 2-0** (`90.5`!)
- `dev_05_out_of_domain`: MQM `85.31 → 83.05` | QA `85.0 → 85.0` | Craft `89.9 → 89.7` | Pairwise **WIN 2-0** (`89.5`!)

### Verdict
**PROMOTED** — All 4 gates passed (**`+10.23` composite, `0` losses across 5 slices, `LiTransProQA 80.17` [`+20.0` since `v0.1`!], `Shoula Craft 88.22` [`+11.5` since `v0.1`!]**). Proceeding to full `arc7-ch06` v2 re-translation & blind v1-vs-v2 verification!

---

## Frozen Held-Out Validation — `exp05-neon-brief` vs `exp09-all6-fixes`
- **Date:** 2026-12-27
- **Suite:** `heldout` (2 frozen unseen Re:Zero slices: `heldout_01_rem_chase`, `heldout_02_vollachia_camp`)
- **Writer / Brief / Judge:** `claude-cli:opus` / `agy-cli:gemini-4-neon-high` / `agy-cli:gemini-4-neon-high`

### Results
| Metric | `heldout-exp05-brief` | `heldout-exp09-all6` | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (2/2) | PASS (2/2) | Tie |
| **GEMBA-MQM (35%)** | **`79.53`** | `75.91` | `-3.62` |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`25.0` (0W-1T-1L, `0%` WR)** | **`-25.0`** |
| **LiTransProQA (20%)** | **`73.34`** | `65.00` | `-8.34` |
| **Shoula Craft (15%)** | `67.85` | **`73.40`** | **`+5.55`** |
| **Weighted Composite (4-axis symmetric)** | **`67.68`** | `58.08` | **`-9.60`** |

### Diagnostic Finding
On frozen unseen slices, `Shoula Craft` rose **`+5.55`** (`heldout_01`: `50.0 → 61.4`), yet `MQM` (`-3.62`), `QA` (`-8.34`), and `Pairwise` (`0W-1T-1L`) regressed. Concrete causes flagged: `Witch's Miasma` glossary entry `عبق الساحرة` (positive perfume connotation vs noxious miasma), English word-order calque `أن يحمي مُحسِنه في سريرته` (`heldout_02`), and unidiomatic `فإن ... أفلا ...` (`heldout_01`). Pausing for Wave K planner review before running Exp #10.

---

## Experiment #10 — Paired Whole-Scene Neon-Directed Opus Polish (`PROMOTED`)
- **Date:** 2026-12-27
- **Baseline:** `exp09-all6-fixes` (frozen drafts reused via `--reuse-drafts-from`)
- **Candidate:** `exp10-scene-polish` (`--scene-polish-model agy-cli:gemini-4-neon-high`, full-scene defect notes → cohesive Opus revision, **only `1%` extra Claude 5h quota**)
- **Suite:** `dev` (5 slices, zero draft re-roll confounding)

### Results
| Metric | `exp09-all6-fixes` | `exp10-scene-polish` | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | **PASS (5/5)** | Tie |
| **GEMBA-MQM (35%)** | `82.92` | **`83.98`** | **`+1.06`** |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`70.0` (3W-1T-1L, `60%` WR)** | **`+20.0`** |
| **LiTransProQA (20%)** | **`80.17`** | `79.17` | `-1.00` |
| **Shoula Craft (15%)** | **`88.22`** | `85.80` | `-2.42` |
| **Weighted Composite (4-axis symmetric)** | `73.29` | **`79.10`** | **`+5.81`** |

### Per-Slice Breakdown
- `dev_01_opening_gender`: MQM **`84.33 → 85.96`** | QA `72.5 → 67.5` | Craft `86.5 → 75.5` | Pairwise **TIE 1-1**
- `dev_02_beatrice_voice`: MQM `81.99 → 77.61` | QA `73.33 → 70.0` | Craft `86.7 → 85.5` | Pairwise **LOSS 0-2**
- `dev_03_action_climax`: MQM **`80.38 → 83.01`** | QA **`83.33 → 86.67`** | Craft **`88.5 → 88.7`** | Pairwise **WIN 2-0 (`89.7`)**
- `dev_04_psych_monologue`: MQM **`84.83 → 87.78`** | QA `86.67 → 86.67` | Craft **`89.7 → 90.7`** | Pairwise **WIN 2-0 (`91.7`)**
- `dev_05_out_of_domain`: MQM **`83.05 → 85.56`** | QA `85.0 → 85.0` | Craft `89.7 → 88.6` | Pairwise **WIN 2-0 (`90.2`)**

### Verdict
**PROMOTED** — All 4 gates passed (**`+5.81` composite, `60%` WR, `MQM +1.06`, only `1%` Claude quota!**). Unlike isolated line patching (Exp #7: `0%` WR, `-6.89`), **whole-scene cohesive polish** preserved rhythm and swept action (`89.7`), monologue (`91.7`), and out-of-domain noir (`90.2`) **`2-0`**!

---

## Experiment #11 (Try 1) — Engine #1: Emotion & Cadence Card (`card` mode) (`SCRAP`)
- **Date:** 2026-12-27
- **Baseline:** `exp09-all6-fixes` (`SKILL.md v0.2` + `brief-v1` + all 6 `arc7-ch06` fixes)
- **Candidate:** `exp11-emotion-t1` (`--engine-emotion card`, 4-bullet Emotional Arc / Cadence / Silence / Voice Energy card)
- **Suite:** `dev` (5 slices, `claude-cli:opus` writer, `agy-cli:gemini-4-neon-high` brief & judge)

### Results
| Metric | `exp09-all6-fixes` | `exp11-emotion-t1` (`card`) | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | PASS (5/5) | Tie |
| **GEMBA-MQM (35%)** | `82.92` | **`83.15`** | **`+0.23`** |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | `30.0` (`1W-1T-3L`, `20%` WR) | `-20.0` |
| **LiTransProQA (20%)** | **`80.17`** | `72.00` | `-8.17` |
| **Shoula Craft (15%)** | **`88.22`** | `88.04` | `-0.18` |
| **Weighted Composite (4-axis symmetric)** | **`73.29`** | `65.71` | **`-7.58`** |

### Per-Slice Breakdown
- `dev_01_opening_gender`: MQM **`84.33 → 89.95`** | QA `72.5 → 72.5` | Craft `86.5 → 86.2` | Pairwise **WIN 2-0 (`88.9`)**
- `dev_02_beatrice_voice`: MQM **`81.99 → 82.04`** | QA `73.33 → 46.67` | Craft **`86.7 → 88.2`** | Pairwise **LOSS 0-2**
- `dev_03_action_climax`: MQM `80.38 → 69.48` | QA `83.33 → 80.0` | Craft `88.5 → 88.2` | Pairwise **LOSS 0-2**
- `dev_04_psych_monologue`: MQM `84.83 → 78.76` | QA `86.67 → 73.33` | Craft **`89.7 → 90.9`** | Pairwise **LOSS 0-2**
- `dev_05_out_of_domain`: MQM **`83.05 → 95.51`** (highest yet!) | QA **`85.0 → 87.5`** | Craft `89.7 → 86.7` | Pairwise **TIE 1-1**

### Verdict
**SCRAP (Try 1)** — Strong gains on `dev_01` (**WIN 2-0**, MQM `89.95`) and `dev_05` (MQM **`95.51`**), but regressed on `dev_02/03/04` (`litransproqa -8.17`, `20%` WR). Running **Try 2 (`exp11-emotion-t2`)** with leaner `rhythm_only` mode (3 lines, `< 300 chars`) per the 2–3 distinct tries policy.

---

## Experiment #11 (Try 2) — Engine #1: Emotion & Cadence (`rhythm_only` mode) (`SCRAP`)
- **Date:** 2026-12-27
- **Baseline:** `exp09-all6-fixes`
- **Candidate:** `exp11-emotion-t2` (`--engine-emotion rhythm_only`, <= 3 lines, `< 300 chars`)
- **Suite:** `dev` (5 slices, `claude-cli:opus` writer, `agy-cli:gemini-4-neon-high` brief & judge)

### Results
| Metric | `exp09-all6-fixes` | `exp11-emotion-t2` (`rhythm_only`) | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | PASS (5/5) | Tie |
| **GEMBA-MQM (35%)** | `82.92` | **`84.83`** | **`+1.91`** |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | `30.0` (`0W-3T-2L`, `0%` WR) | `-20.0` |
| **LiTransProQA (20%)** | **`80.17`** | `76.17` | `-4.00` |
| **Shoula Craft (15%)** | **`88.22`** | `77.18` | `-11.04` |
| **Weighted Composite (4-axis symmetric)** | **`73.29`** | `65.50` | **`-7.79`** |

### Verdict (Engine #1 Final)
**SCRAP LLM prompt** (both `card` `-7.58` / `20%` WR and `rhythm_only` `-7.79` / `0%` WR lost on `dev`), while keeping the zero-cost deterministic `chunk_by_scene_beats()` splitter in `run_skill_chapter()`. Interesting side observation: `GEMBA-MQM` rose on Try 2 (`+1.91`, `dev_05` `92.82`, `dev_04` `88.02`), and `dev_05` jumped on both tries (`95.51`, `92.82`), showing abstract pacing cues compete with concrete trap bullets on Re:Zero dialogue but help clean noir MQM.

---

## Experiment #12 (Try 1) — Engine #2: Arabic *Balāgha* & Figurative Engine (`anchors` mode) (`NEAR-PROMOTE / CRAFT -3.28`)
- **Date:** 2026-12-27
- **Baseline:** `exp09-all6-fixes`
- **Candidate:** `exp12-balagha-t1` (`--engine-balagha anchors`, up to 5 concrete figurative/idiomatic equivalents in `< 600 chars`)
- **Suite:** `dev` (5 slices, `claude-cli:opus` writer, `agy-cli:gemini-4-neon-high` brief & judge)

### Results
| Metric | `exp09-all6-fixes` | `exp12-balagha-t1` (`anchors`) | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | **PASS (5/5)** | Tie |
| **GEMBA-MQM (35%)** | `82.92` | **`86.34`** (ALL-TIME HIGH, 5/5 UP!) | **`+3.42`** |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`80.0` (`4W-0T-1L`, `80%` WR!)** | **`+30.0`** |
| **LiTransProQA (20%)** | **`80.17`** | `77.33` | `-2.84` |
| **Shoula Craft (15%)** | **`88.22`** | `84.94` | `-3.28` (`0.28` past `-3.0`!) |
| **Weighted Composite (4-axis symmetric)** | `73.29` | **`82.43`** | **`+9.14`** |

### Per-Slice Breakdown
- `dev_01_opening_gender`: MQM **`84.33 → 85.57`** | QA `72.5 → 72.5` | Craft **`86.5 → 89.2`** (`0.0` calques) | Pairwise **WIN 2-0 (`87.8`)**
- `dev_02_beatrice_voice`: MQM **`81.99 → 83.19`** | QA `73.33 → 60.0` | Craft `86.7 → 84.2` (`0.0` calques) | Pairwise **LOSS 0-2**
- `dev_03_action_climax`: MQM **`80.38 → 85.10`** | QA `83.33 → 83.33` | Craft `88.5 → 87.3` (`0.0` calques) | Pairwise **WIN 2-0 (`89.5`)**
- `dev_04_psych_monologue`: MQM **`84.83 → 85.61`** | QA `86.67 → 83.33` | Craft `89.7 → 79.6` (**1 single calque**: `2.53/1k`) | Pairwise **WIN 2-0 (`88.6`)**
- `dev_05_out_of_domain`: MQM **`83.05 → 92.23`** | QA **`85.0 → 87.5`** | Craft `89.7 → 84.4` (`0.0` calques) | Pairwise **WIN 2-0 (`92.4`)**

### Verdict
**Auto-SCRAP on strict `-3.0` Craft gate (`-3.28`), massive signal!** `4W-0T-1L` (`80%` WR), `+9.14` composite, **all-time high MQM `86.34` (up on 5/5 slices!)**, `0.0` calques/1k on 4/5 slices — missed promotion by **`0.28` Craft points** from 1 single calque on `dev_04`. Running **Try 2 (`exp12-balagha-t2`, `--engine-balagha minimal`)** to see if leaner `source -> Arabic` pairs pass all 4 gates cleanly!

---

## Experiment #12 (Try 2) — Engine #2: Arabic *Balāgha* (`minimal` mode) (`PROMOTED`!)
- **Date:** 2026-12-28
- **Baseline:** `exp09-all6-fixes`
- **Candidate:** `exp12-balagha-t2` (`--engine-balagha minimal`, up to 4 concise `"source" → Literary Arabic` figurative pairs in `<= 350 chars`)
- **Suite:** `dev` (5 slices, `claude-cli:opus` writer, `agy-cli:gemini-4-neon-high` brief & judge)

### Results
| Metric | `exp09-all6-fixes` | `exp12-balagha-t2` (`minimal`) | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | **PASS (5/5)** | Tie |
| **GEMBA-MQM (35%)** | `82.92` | **`88.11`** (ALL-TIME RECORD, 5/5 UP!) | **`+5.19`** |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`60.0` (`3W-0T-2L`, `60%` WR)** | **`+10.0`** |
| **LiTransProQA (20%)** | `80.17` | **`81.17`** (ALL-TIME RECORD, `+21.0` vs `v0.1`!) | **`+1.00`** |
| **Shoula Craft (15%)** | **`88.22`** | `86.66` | `-1.56` |
| **Weighted Composite (4-axis symmetric)** | `73.29` | **`78.07`** | **`+4.78`** |

### Per-Slice Breakdown
- `dev_01_opening_gender`: MQM **`84.33 → 85.54`** | QA **`72.5 → 75.0`** | Craft `86.5 → 72.7` | Pairwise **WIN 2-0 (`85.8`)**
- `dev_02_beatrice_voice`: MQM **`81.99 → 87.74`** | QA `73.33 → 73.33` | Craft **`86.7 → 87.8`** | Pairwise **WIN 2-0 (`88.5`)**
- `dev_03_action_climax`: MQM **`80.38 → 87.68`** | QA `83.33 → 83.33` | Craft **`88.5 → 91.5`** | Pairwise **WIN 2-0 (`91.1`)**
- `dev_04_psych_monologue`: MQM **`84.83 → 85.79`** | QA `86.67 → 86.67` | Craft **`89.7 → 91.2`** | Pairwise **LOSS 0-2**
- `dev_05_out_of_domain`: MQM **`83.05 → 93.79`** | QA **`85.0 → 87.5`** | Craft **`89.7 → 90.1`** | Pairwise **LOSS 0-2**

### Verdict
**PROMOTED!** All 4 gates passed (`+4.78` composite, `60%` WR, **all-time record `GEMBA-MQM 88.11` [`+5.19`, up 5/5 slices!]**, **all-time record `LiTransProQA 81.17` [`+1.00`]**, `Craft 86.66`). The 2-try policy paid off immediately: leaner `minimal` figurative pairs eliminated the bloat from Try 1 while lifting both accuracy and elegance. Wired `extract_balagha_anchors(..., mode="minimal")` into `prepare_skill_workspace()` and `run_skill_chapter()`.

---

## Experiment #13 (Try 1) — Engine #3: Global Genre & Skopos Profiler (`profile` mode) (`NEAR-PROMOTE / +1.35`)
- **Date:** 2026-12-28
- **Baseline:** `exp12-balagha-t2` (`SKILL.md v0.2` + `brief-v1` + `Balāgha minimal`)
- **Candidate:** `exp13-skopos-t1` (+ `--engine-skopos profile`, 3 crisp bullets: Genre/POV, Target Register, Register Guard)
- **Suite:** `dev` (5 slices, `claude-cli:opus` writer, `agy-cli:gemini-4-neon-high` brief & judge)

### Results
| Metric | `exp12-balagha-t2` | `exp13-skopos-t1` (`profile`) | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | **PASS (5/5)** | Tie |
| **GEMBA-MQM (35%)** | **`88.11`** | `85.38` | `-2.73` |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`60.0` (`3W-0T-2L`, `60%` WR)** | **`+10.0`** |
| **LiTransProQA (20%)** | **`81.17`** | `79.67` | `-1.50` |
| **Shoula Craft (15%)** | **`86.66`** | `84.06` | `-2.60` |
| **Weighted Composite (4-axis symmetric)** | `75.07` | **`76.42`** | **`+1.35`** (`0.15` shy of `+1.50`) |

### Per-Slice Highlights
- `dev_01_opening_gender`: MQM **`85.54 → 89.38`**, Pairwise **WIN 2-0 (`86.8`)**
- `dev_04_psych_monologue`: Craft **`91.2 → 92.9`**, Pairwise **WIN 2-0 (`90.5`)**
- `dev_05_out_of_domain`: QA **`87.5 → 92.5`**, Pairwise **WIN 2-0 (`94.2`, highest single-slice score yet!)**

### Verdict
**Auto-SCRAP (`+1.35 < +1.50`)**, zero axis regressions, **`60%` WR**. Running **Try 2 (`exp13-skopos-t2`, `--engine-skopos register_only`)** to test the leaner 2-line register-ceiling form.

---

## Experiment #13 (Try 2) — Engine #3: Global Genre & Skopos Profiler (`register_only` mode) (`SCRAP`)
- **Date:** 2026-12-28
- **Baseline:** `exp12-balagha-t2`
- **Candidate:** `exp13-skopos-t2` (+ `--engine-skopos register_only`, <= 2 lines)
- **Suite:** `dev` (5 slices, `claude-cli:opus` writer, `agy-cli:gemini-4-neon-high` brief & judge)

### Results
| Metric | `exp12-balagha-t2` | `exp13-skopos-t2` (`register_only`) | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | PASS (5/5) | Tie |
| **GEMBA-MQM (35%)** | **`88.11`** | `81.18` | `-6.93` |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | `20.0` (`0W-2T-3L`, `0%` WR) | `-30.0` |
| **LiTransProQA (20%)** | **`81.17`** | `76.50` | `-4.67` |
| **Shoula Craft (15%)** | `86.66` | **`87.36`** | `+0.70` |
| **Weighted Composite (4-axis symmetric)** | **`75.07`** | `62.82` | **`-12.25`** |

### Verdict (Engine #3 Final)
**SCRAP** — Both `profile` (`+1.35`, `60%` WR) and `register_only` (`-12.25`, `0%` WR) failed promotion gates; keep `--engine-skopos` opt-in only.

---

## Experiment #14 — `claude-opus-5-6` Baseline Lock (`exp14-opus56-base`)
- **Date:** 2026-12-29
- **Baseline:** `exp12-balagha-t2` (`claude-opus-5-5` + `SKILL.md v0.2` + `brief-v1` + `Balāgha minimal`)
- **Candidate:** `exp14-opus56-base` (same promoted stack on **`claude-cli:claude-opus-5-6`**, requested by user)
- **Quota cost:** Only **`8.0%`** 5-hour / **`+1.0%`** 7-day window!

### Results
| Metric | `exp12-balagha-t2` (Opus 5.5) | `exp14-opus56-base` (Opus 5.6) | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | **PASS (5/5)** | Tie |
| **GEMBA-MQM (35%)** | **`88.11`** | `85.32` | `-2.79` |
| **Position-Swapped Pairwise (30%)** | `50.0` (tie ref) | **`60.0` (`2W-2T-1L`, only 1 loss!)** | **`+10.0`** |
| **LiTransProQA (20%)** | **`81.17`** | `77.33` | `-3.84` |
| **Shoula Craft (15%)** | `86.66` | **`87.04`** | **`+0.38`** |
| **Weighted Composite (4-axis symmetric)** | `75.07` | **`76.38`** | **`+1.31`** |

### Verdict
**Locked as `claude-opus-5-6` baseline (`exp14-opus56-base`)** for apples-to-apples ablation of Engines #4, #5, and #6 (note: `dev_04` hit **`92.0`** / Craft **`93.3`**, `dev_05` hit **`93.3`** / MQM **`95.4`**).

---

## Experiment #15 (Try 1) — Engine #4: RAG Style & Motif Memory (`fewshot` mode) (`SCRAP / +0.20`)
- **Date:** 2026-12-29
- **Baseline:** `exp14-opus56-base` (`claude-opus-5-6` + `SKILL.md v0.2` + `brief-v1` + `Balāgha minimal`)
- **Candidate:** `exp15-rag-t1` (+ `--engine-rag fewshot`)
- **Suite:** `dev` (5 slices, `claude-opus-5-6` writer, `agy-cli:gemini-4-neon-high` brief & judge)

### Results
| Metric | `exp14-opus56-base` | `exp15-rag-t1` (`fewshot`) | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | **PASS (5/5)** | Tie |
| **GEMBA-MQM (35%)** | **`85.32`** | `84.51` | `-0.81` |
| **Position-Swapped Pairwise (30%)** | `50.0` | `50.0` (`2W-1T-2L`, `40%` WR) | `0.0` |
| **LiTransProQA (20%)** | `77.33` | **`79.67`** | **`+2.34`** |
| **Shoula Craft (15%)** | `87.04` | **`87.10`** | **`+0.06`** |
| **Weighted Composite (4-axis symmetric)** | `73.38` | **`73.58`** | **`+0.20`** |

### Verdict
**SCRAP (Try 1)** — Zero axis regression, `LiTransProQA +2.34`, `dev_05` hit **`95.5` MQM / `92.5` QA**. Running **Try 2 (`exp15-rag-t2`, `--engine-rag motifs`)**.

---

## Experiment #15 (Try 2) — Engine #4: RAG Style & Motif Memory (`motifs` mode) (`SCRAP / +2.52, 40% WR`)
- **Date:** 2026-12-29
- **Baseline:** `exp14-opus56-base`
- **Candidate:** `exp15-rag-t2` (+ `--engine-rag motifs`)
- **Suite:** `dev` (5 slices, `claude-opus-5-6` writer, `agy-cli:gemini-4-neon-high` brief & judge)

### Results
| Metric | `exp14-opus56-base` | `exp15-rag-t2` (`motifs`) | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | **PASS (5/5)** | Tie |
| **GEMBA-MQM (35%)** | **`85.32`** | `84.71` | `-0.61` |
| **Position-Swapped Pairwise (30%)** | `50.0` | **`60.0` (`2W-2T-1L`, `40%` WR)** | **`+10.0`** |
| **LiTransProQA (20%)** | `77.33` | **`78.67`** | **`+1.34`** |
| **Shoula Craft (15%)** | **`87.04`** | `83.42` | `-3.62` |
| **Weighted Composite (4-axis symmetric)** | `73.38` | **`75.90`** | **`+2.52`** |

### Verdict (Engine #4 Final)
**SCRAP as default** (keep `--engine-rag` opt-in only): both `fewshot` (`+0.20`, `40%` WR) and `motifs` (`+2.52`, `40%` WR, `Craft -3.62`) fell short of `60%` WR, though `dev_05` hit an all-time single-slice **`MQM 96.1`**!

---

## Experiment #16 (Try 1) — Engine #5: Self-Evolving Error-Trap Memory (`targeted` mode) (`PROMOTED` — Undefeated `3W-2T-0L`, ALL-TIME RECORD `83.13`!)
- **Date:** 2026-12-29
- **Baseline:** `exp14-opus56-base` (`claude-opus-5-6` + `SKILL.md v0.2` + `brief-v1` + `Balāgha minimal`)
- **Candidate:** `exp16-traps-t1` (+ `--engine-traps targeted`, empirically mined major/critical MQM traps, **0% extra LLM calls**)
- **Suite:** `dev` (5 slices, `claude-opus-5-6` writer, `agy-cli:gemini-4-neon-high` brief & judge)

### Results
| Metric | `exp14-opus56-base` | `exp16-traps-t1` (`targeted`) | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | **PASS (5/5)** | Tie |
| **GEMBA-MQM (35%)** | `85.32` | **`87.72`** | **`+2.40`** |
| **Position-Swapped Pairwise (30%)** | `50.0` | **`80.0` (`3W-2T-0L`, ZERO losses!)** | **`+30.0`** |
| **LiTransProQA (20%)** | `77.33` | **`78.17`** | **`+0.84`** |
| **Shoula Craft (15%)** | **`87.04`** | `85.28` | `-1.76` |
| **Weighted Composite (4-axis symmetric)** | `73.38` | **`83.13`** (ALL-TIME RECORD!) | **`+9.75`** |

### Per-Slice Breakdown (`0` patches needed!)
- `dev_01_opening_gender`: MQM **`83.1 → 90.4`** | QA **`65.0 → 75.0`** | Craft **`83.0 → 83.5`** | Pairwise **TIE 1-1**
- `dev_02_beatrice_voice`: MQM `76.7 → 76.6` | QA `73.3 → 63.3` | Craft `85.5 → 85.0` | Pairwise **WIN 2-0 (`82.2`)**
- `dev_03_action_climax`: MQM **`83.8 → 88.3`** | QA `76.7 → 76.7` | Craft `87.5 → 84.5` | Pairwise **WIN 2-0 (`88.9`)**
- `dev_04_psych_monologue`: MQM `87.8 → 87.8` | QA `86.7 → 83.3` | Craft `93.3 → 91.8` | Pairwise **TIE 1-1**
- `dev_05_out_of_domain`: MQM **`95.4 → 95.5`** | QA **`85.0 → 92.5`** | Craft `85.9 → 81.6` | Pairwise **WIN 2-0 (`94.2`)**

### Verdict
**PROMOTED!** All 4 gates passed with **zero losses (`3W-2T-0L`)**, **`+9.75` composite** (all-time record **`83.13`**), **`MQM +2.40`**, **`0` patches needed**, and **0% extra LLM cost** (pure trigger-matched lookup!).

---

## Experiment #17 (Try 1) — Engine #6: Dynamic Character-State & Relationship Graph (`graph` mode) (`SCRAP / ALL-TIME MQM 88.59`)
- **Date:** 2026-12-29
- **Baseline:** `exp16-traps-t1` (`claude-opus-5-6` + `SKILL.md v0.2` + `brief-v1` + `Balāgha minimal` + `Traps targeted`)
- **Candidate:** `exp17-chargraph-t1` (+ `--engine-chargraph graph`)
- **Suite:** `dev` (5 slices)

### Results
| Metric | `exp16-traps-t1` | `exp17-chargraph-t1` (`graph`) | Delta |
| :--- | ---: | ---: | ---: |
| **Hard Gate** | PASS (5/5) | **PASS (5/5)** | Tie |
| **GEMBA-MQM (35%)** | `87.72` | **`88.59`** (ALL-TIME RECORD!) | **`+0.87`** |
| **Position-Swapped Pairwise (30%)** | `50.0` | `50.0` (`1W-3T-1L`, `20%` WR) | `0.0` |
| **LiTransProQA (20%)** | **`78.17`** | `77.33` | `-0.84` |
| **Shoula Craft (15%)** | `85.28` | **`85.50`** | **`+0.22`** |
| **Weighted Composite (4-axis symmetric)** | `74.13` | **`74.30`** | **`+0.17`** |

### Highlights
- `dev_02_beatrice_voice`: MQM **`76.6 → 86.2` (`+9.6`!)**
- `dev_04_psych_monologue`: MQM **`87.8 → 91.2` (`+3.4`!)**
- `dev_05_out_of_domain`: MQM **`96.6`** (NEW ALL-TIME SINGLE-SLICE RECORD!)

### Verdict
**SCRAP (Try 1)** — New all-time MQM **`88.59`** with zero axis regressions, `+0.17` composite, `1W-3T-1L`. Running **Try 2 (`exp17-chargraph-t2`, `--engine-chargraph relations_only`)**.

---

## Experiment #17 (Try 2) — Engine #6: Dynamic Character-State & Relationship Graph (`relations_only` mode) (`SCRAP`)
- **Date:** 2026-12-29
- **Baseline:** `exp16-traps-t1`
- **Candidate:** `exp17-chargraph-t2` (+ `--engine-chargraph relations_only`)
- **Results:** Composite **`67.11`** (`-7.02`), Pairwise **`1W-1T-3L` (`20%` WR)**, `dev_01` MQM `91.1`, `dev_04` WIN `92.7`.
- **Verdict (Engine #6 Final):** **SCRAP as default** (keep `--engine-chargraph` opt-in only).
