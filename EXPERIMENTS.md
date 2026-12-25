# Qalam Controlled Translation Experiments (`EXPERIMENTS.md`)

**Rule Promotion Policy:** No rule is added to `.agents/skills/qalam-translate/SKILL.md` unless it **wins a controlled, blind, anonymized A/B test** against the previous best version on the exact same model and source slice.

---

## Experiment #1 — No Skill vs Lean `qalam-translate` v0.1 + Deterministic Harness
- **Date:** 2026-12-25
- **Source Slice:** Re:Zero Arc 7, Chapter 1 (`arc7-ch01`), paragraphs `P001–P030` (~700 EN words: Ram opening, Emilia/Patrasche gender traps, Echidna dialogue, Volcanica scene).
- **Writer Model (held constant):** `claude-cli:opus`
- **Blind Judge (0% Claude quota):** `agy-cli:gemini-4-neon-high` with randomized labels (`X = ARM_B_SKILL`, `Y = ARM_A_NOSKILL`).
- **Arm A (No Skill):** Bare prompt (*"Translate this English novel excerpt into Arabic..."*), no `SKILL.md`, no `context.md`, no `ID|Arabic` harness.
- **Arm B (`qalam-translate` v0.1):** Minimal 3-rule `SKILL.md` (`< 1.5 KB`) + filtered `context.md` (5 glossary terms, 10 characters) + indexed `input.txt` (`P001 | ...`) + minimal `check` guards.

### Results
| Metric | Arm A (No Skill) | Arm B (`qalam-translate` v0.1) | Delta |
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
**PROMOTED:** `qalam-translate` v0.1 + minimal `ID|Arabic` harness **decisively beat No Skill (`77` vs `54`, `+23` points)** using only 3 core rules.

### Key Failure Modes Found in Arm B (Next Single-Rule Ablation Candidates)
1. **Species/title gender agreement (`-6` vs Arm A):** Arm B wrote `تنين الأرض السوداء، باتراش، الرابضة` instead of feminine `تنينة الأرض السوداء` (Patrasche is female).
2. **Register flattening vs slang drift:** Arm B kept clean MSA for Anastasia's Kansai-ben (avoiding Arm A's jarring regional slang `خلّونا نحاول نرتّب اللي صار`), at the cost of flattening her distinctive voice.
3. **Remaining subtle calques (3 detected + 4 judge-caught):** `حرفيًّا`, `بحق السماء`, `لم يكونوا في أي مكان`, `بحد ذاته`.

---

## Champion Baseline `v0.1` — `QalamEval` 5-Slice Dev Suite
- **Date:** 2026-12-25
- **Skill:** `.agents/skills/qalam-translate/SKILL.md` (`v0.1`, 3 minimal rules)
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
| **Qalam Craft (15%)** | `76.72` | **`80.72`** | **`+4.00`** |
| **Weighted Composite (4-axis symmetric)** | `67.29` | **`81.84`** | **`+14.55`** |

### Per-Slice Breakdown
- `dev_01_opening_gender`: MQM `86.95 → 87.38` | QA `45.0 → 47.5` | Craft `58.8 → 68.6` | Pairwise **TIE (`base, cand`)**
- `dev_02_beatrice_voice`: MQM `86.70 → 81.77` | QA `46.67 → 50.0` | Craft `81.4 → 79.5` | Pairwise **WIN 2-0**
- `dev_03_action_climax`: MQM `76.58 → 76.12` | QA `60.0 → 73.33` | Craft `92.8 → 89.9` | Pairwise **WIN 2-0**
- `dev_04_psych_monologue`: MQM `88.22 → 82.44` | QA `76.67 → 83.33` | Craft `87.3 → 74.6` | Pairwise **WIN 2-0**
- `dev_05_out_of_domain`: MQM `72.19 → 89.01` (`+16.82`) | QA `72.5 → 85.0` (`+12.5`) | Craft `63.3 → 91.0` (`+27.7`) | Pairwise **WIN 2-0** (`major 8→3`, `minor 12→6`)

### Verdict
**PROMOTED → `qalam-translate` `v0.2`** (All 4 gates passed: Gate PASS, `+14.55` composite delta, `80%` pairwise win rate, zero axis regression across the 3 standalone axes).
- **Strongest proof of generalization:** `dev_05_out_of_domain` (completely unseen noir scene) jumped `+16.82` MQM, `+12.5` QA, and `+27.7` Craft, cutting major errors from `8 → 3`.
