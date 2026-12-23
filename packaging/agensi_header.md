---
name: turnaround-studio
description: Concept-art studio for characters and firearms on the Google Gemini API. Interviews you (browser form or terminal), then runs a Plan, Act, Critique, Refine loop that generates a render from your reference images and checks it against a rule checklist. Pipelines A (character turnaround) and C (weapon studio) are validated; D (catalog sheet) is beta.
---

# Turnaround Studio (v{VERSION})

Needs: Python 3.10+, a Google Gemini API key (paid usage, about $0.15 to $0.50 per finished render), and your own reference images. MIT licence.

## Setup (once)
1. Run every command from this skill's folder.
2. `python -m venv .venv && .venv/bin/pip install -r requirements.txt`
3. `cp .env.example .env`, then put your key in `.env` as `GEMINI_API_KEY=...`. Optional: `OPENROUTER_API_KEY` for free/cheap planner and critic models, `DAILY_BUDGET_USD` to cap spend.
4. Create a job: `jobs/<name>/refs/` with your reference images (the folder is created on first use).

## What this skill does on your machine
- **Network:** calls the Google Gemini API (via the `google-genai` SDK) with your reference images and prompts. If a job selects an OpenRouter model, it also calls `openrouter.ai`. No other hosts, no telemetry.
- **Credentials:** reads `GEMINI_API_KEY` (and optional `OPENROUTER_API_KEY`, model and budget settings) from `.env` or the environment, and sends each key only to its own provider. Keys are never written to logs or job files.
- **Local web form:** `scripts/ui.py` starts a server on `127.0.0.1` only, protected by a one-time token, and opens your browser. It only edits `job_config.json` and starts the harness for the job you chose.
- **Processes:** the form starts `scripts/harness.py` as a child process. Nothing else is executed.
- **Files:** writes only inside the job folder (renders, `audit_log.json`, `usage.json`) and a spend log at `jobs/.spend.jsonl`.

## Quality and limits
- The critic is an AI model. It catches gross defects reliably and subtle ones (a curved versus straight magazine, a wrong stock type) only when a rule asks for a count or a comparison, so add `extra_critic_rules` for the parts you care about and check the render yourself.
- Render rights depend on your references and the Gemini terms. You are responsible for what you generate.

# Workflow

