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
