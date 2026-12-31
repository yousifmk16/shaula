# Shoula (`shoula`) — شولة

Automated dual-model **novel & script-to-Arabic** translation pipeline combining **Gemini 4 Neon** (long-context orchestrator, pre-translation brief, *Balāgha* anchors) and **Claude Opus 5.6** (literary Arabic writer), grounded in **Anti-‘Aranjiyyah (مكافحة العرنجية)** from Ahmad Al-Ghamdi's *«العرنجية: بلسان عربي هجين»*.

Supports **Re:Zero Arc 7** (pre-seeded project) as well as **any novel, subtitle file (`.srt`, `.vtt`, `.ass`), visual novel / game script, screenplay, HTML page, or PDF**.

---

## Architecture — المعمارية

1. **Pass 1 — Orchestrator & Brief (`agy-cli:gemini-4-neon-high` default):** Reads the scene/batch (EN + optional aligned JP raw), filtered glossary & character voice bible, and emits:
   - A compact **Pre-Translation Literary Brief** (`brief-v1`) flagging gender/species traps, idioms, voice cues, and calque risks.
   - **Engine #2 — Arabic *Balāgha* Anchors (`minimal`):** Concrete figurative/idiomatic pairings (`"source" → Literary Arabic`).
2. **Zero-Cost Upstream Guards:**
   - **Engine #5 — Self-Evolving Error-Trap Memory (`targeted`):** Trigger-matched lookup of empirically mined major/critical MQM traps (`error_traps.yaml`).
   - **Scene-Beat Chunking:** Splits chapters on natural scene breaks (`△▼△▼△▼△`, `***`, `---`) rather than arbitrary line counts.
   - **Cross-Batch Term Lock:** Persists newly introduced proper nouns and world terms across batches (`running_terms.json`).
3. **Pass 2 — Literary Arabic Writer (`claude-cli:claude-opus-5-6` default):** Translates indexed `P001 | ...` units using the lean 4-rule `shoula-translate` skill (`v0.2`), enforcing a hard **95% Claude 5-hour quota guard**.
4. **Pass 3 — Deterministic Anti-‘Aranjiyyah QA & Typography:** Runs the 66-rule **Anti-‘Aranjiyyah Engine v3.1** (`F1 = 1.000`, `0` false positives), gender/placeholder/script-leak checks, optional surgical patching, and Arabic literary typography normalization (`، ؛ ؟ «...»`).

*Optional opt-in engines (available via eval/CLI flags for experimentation):* Emotion & Cadence (`--engine-emotion`), Genre & Skopos Profiler (`--engine-skopos`), RAG Style & Motif Memory (`--engine-rag`), and Dynamic Character-State & Relationship Graph (`--engine-chargraph`).

---

## Benchmark Progression (`ShoulaEval`, Zero BLEU / Zero chrF++)

Evaluated with `GEMBA-MQM` (35%), position-swapped blind `Pairwise` (30%), `LiTransProQA` (20%), and `Shoula Craft` (15%) — plus source-blind `Transept-AI` literary reading judges (`shoula eval-transept`).

| Stage | Writer | Key Addition | MQM | QA | Craft | Composite / Outcome |
| :--- | :--- | :--- | ---: | ---: | ---: | :--- |
| Bare Prompt (Exp #1) | Opus | No skill, no harness | — | — | `33.5` | `54/100` blind (`24.83` calques/1k) |
| `champion-v0.1` | Opus | 3-rule skill + `ID\|Arabic` | `82.13` | `60.17` | `76.72` | `74.69` (`77/100` blind, `+23`) |
| `exp02` (`v0.2`) | Opus | Rule 4: Anti-‘Aranjiyyah syntax | `83.34` | `67.83` | `80.72` | `81.84` (**`80%` WR `4W-1T-0L`**) |
| `exp05-neon-brief` | Opus | Gemini 4 Neon Pass 1 brief | `83.96` | `75.67` | `83.62` | `78.06` (**`100%` WR held-out**) |
| `exp09-all6-fixes` | Opus | Voice, novel prose, term lock | `82.92` | `80.17` | `88.22` | `82.29` (**`3W-2T-0L`**) |
| `exp12-balagha-t2` | Opus | **Engine #2:** *Balāgha* (`minimal`) | **`88.11`** | **`81.17`** | `86.66` | `78.07` (**`60%` WR `3W-0T-2L`**) |
| **`exp16-traps-t1`** | **Opus 5.6** | **Engine #5:** Error-Trap Memory | **`87.72`** | `78.17` | `85.28` | **`83.13` (`3W-2T-0L`, `0.00` calques/1k)** |

### Head-to-Head Deterministic Comparison (Same `claude-opus-5-6` Model & Glossary)

| Benchmark (`dev`, 5 slices) | `TranslateBooksWithLLMs` | **Shoula Champion (`exp16-traps-t1`)** |
| :--- | ---: | ---: |
| **Avg Stylometric Craft** | `58.44` | **`85.28` (`+26.84`)** |
| **Avg Calques / 1k words** | `5.90` (`10` hits) | **`0.00` (`0` hits, `100/100` on 5/5 slices)** |

---

## Quickstart — البداية السريعة

```powershell
# 1. Install dependencies
uv sync

# 2. Configure API keys / CLI logins
Copy-Item .env.example .env
# Edit .env, or sign in to `claude` and `agy` subscriptions

# 3. Check providers & Claude Pro/Max quota guard
uv run shoula providers
uv run shoula quota

# 4. Drop in ANY chapter or script (auto-detects format & Re:Zero project)
uv run shoula drop path\to\chapter.txt
uv run shoula drop path\to\episode.srt

# 5. Or launch the local Linear Precision Drag-and-Drop UI / folder watcher
uv run shoula dropzone    # http://127.0.0.1:8787
uv run shoula watch       # drop/inbox/ -> drop/outbox/

# 6. Translate a full chapter inside a Shoula project (resumable batches)
uv run shoula skill translate rezero-arc7 --chapter arc7-ch07

# 7. Human-translator workspace, round-trip & Phase 3 engines (0% LLM optional)
uv run shoula studio rezero-arc7 --chapter arc7-ch06   # http://127.0.0.1:8788 (3-pane EN | JP | RTL AR)
uv run shoula export-xliff rezero-arc7 -c arc7-ch06 -o ch06.xliff
uv run shoula import-xliff rezero-arc7 -c arc7-ch06 --in ch06.xliff
uv run shoula rerank draft_a.md draft_b.md draft_c.md --en-source source_en.txt
uv run shoula graph rezero-arc7 -c 12 --set-state "Subaru=leading rebellion"
uv run shoula diacritize chapter.ar.md -o chapter.ar.diac.md

# 8. Run benchmarks & audits
uv run shoula benchmark
uv run shoula lint path\to\arabic.md
uv run shoula eval-transept rezero-arc7 --suite dev --run-a exports/evals/exp16-traps-t1
```

## Supported Providers

| Provider | Auth / Env | Default Role |
| :--- | :--- | :--- |
| `agy-cli` | `agy login` | Pass 1 Orchestrator, Brief, *Balāgha* & Judges (`gemini-4-neon-high`) |
| `claude-cli` | `claude auth login` | Pass 2 Literary Arabic Writer (`claude-opus-5-6`, 95% 5h guard) |
| `gemini` / `gemini-cli` | `GEMINI_API_KEY` / Google login | Alternative Pass 1 / Judge |
| `anthropic` | `ANTHROPIC_API_KEY` | API Writer & Editor |
| `openrouter` / `openai` / `ollama` | API key / local server | Flexible stage overrides |
| `mock` | None | Offline deterministic testing |

## Running Tests & Verification

```powershell
uv run ruff check src tests
uv run pytest -q
uv run shoula benchmark
```

## Third-Party Attributions

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for attributions (including `Transept-AI/translation-judges` — MIT code / CC BY 4.0 prompts).
