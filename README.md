# Shaula (`shaula`) — قلم

Automated novel-to-Arabic CLI translation pipeline powered by a hybrid **Gemini (Long-Context Orchestrator) + Claude (Literary Writer)** architecture, with an **Anti-‘Aranjiyyah (مكافحة العرنجية)** engine based on Ahmad Al-Ghamdi's *العرنجية: بلسان عربي هجين* at its core.

Pre-configured with a ready-to-use starter project for **Re:Zero − Starting Life in Another World (Arc 7: The Land of Wolves)**.

---

## Architecture — المعمارية

1. **Pass 1 — Analyzer / Orchestrator (Gemini default):** Reads the full chapter (EN + optional JP raw), rolling summaries of prior chapters, and the project's glossary & character voice bible. Extracts newly encountered terms/characters, resolves Arabic grammatical gender (`ذكر`/`أنثى`) and speakers, notes JP-vs-EN nuance, and plans clean chunk boundaries.
2. **Pass 2 — Literary Arabic Writer (Claude default):** Translates each chunk using Gemini's scene brief, the locked glossary & character voices, the chosen Arabic tone preset, and the Anti-‘Aranjiyyah rulebook.
3. **Pass 3 — Anti-‘Aranjiyyah & Fidelity QA Editor (Claude/Gemini default):** Runs the deterministic Arabic **Anti-‘Aranjiyyah Linter** + glossary adherence checks + paragraph parity check, then revises the draft into clean, authentic, novel-grade Arabic prose.

Supported providers for **any** stage:
- `gemini` (`GEMINI_API_KEY`)
- `anthropic` (`ANTHROPIC_API_KEY`)
- `openrouter` (`OPENROUTER_API_KEY`)
- `openai` (`OPENAI_API_KEY`, configurable `OPENAI_BASE_URL` for OpenAI, DeepSeek, Groq, LM Studio, vLLM)
- `ollama` (`OLLAMA_BASE_URL`, default `http://localhost:11434`)
- `mock` (offline deterministic dry-run/test mode)

---

## Quickstart — البداية السريعة

```powershell
# 1. Install dependencies
uv sync

# 2. Configure API keys
Copy-Item .env.example .env
# Edit .env with your keys

# 3. Inspect provider status & pre-seeded Re:Zero Arc 7 project
uv run shaula providers
uv run shaula status rezero-arc7
uv run shaula glossary list rezero-arc7

# 4. Import Arc 7 Chapter 1 (local .txt/.md, URL, or EPUB)
uv run shaula import rezero-arc7 --chapter arc7-ch01 --en path\to\ch1_en.txt --jp path\to\ch1_jp.txt --title "Initiation"

# 5. Run the 3-pass pipeline (add --auto to auto-approve new terms)
uv run shaula translate rezero-arc7 --chapter arc7-ch01

# Dry-run without API keys
uv run shaula translate rezero-arc7 --chapter arc7-ch01 --provider-override mock --auto

# 6. Lint any Arabic file for ‘Aranjiyyah calques
uv run shaula lint projects\rezero-arc7\chapters\arc7-ch01\final.md

# 7. Export to Markdown, standalone RTL HTML, or RTL EPUB 3
uv run shaula export rezero-arc7 --format epub
```

## Common Commands

| Command | Description |
| --- | --- |
| `shaula init <slug> --title "..."` | Create a new novel project |
| `shaula import <slug> --chapter <id> --en ... [--jp ...]` | Import chapter from `.txt`/`.md` or URL |
| `shaula import-epub <slug> <file.epub> [--list \| --chapters 1-5]` | Import chapters from an EPUB |
| `shaula analyze <slug> --chapter <id>` | Run Pass 1 (analysis + term extraction) |
| `shaula translate <slug> --chapter <id> [--from-stage qa]` | Run/resume full 3-pass translation |
| `shaula glossary list\|approve\|add <slug>` | Manage locked & pending terminology |
| `shaula characters list\|approve\|add <slug>` | Manage character genders & voices |
| `shaula lint <file>` | Run deterministic Anti-‘Aranjiyyah linter |
| `shaula export <slug> --format md\|html\|epub` | Export translated chapters |
| `shaula providers` | Check configured LLM provider status |
| `shaula status <slug>` | Show project progress and artifacts |

## Running Tests

```powershell
uv run pytest -v
```
