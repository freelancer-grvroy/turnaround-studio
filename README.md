# Turnaround Studio

Automated concept art turnaround and firearm studio harness built on **Harness Engineering** and **Loop Engineering** (`Plan -> Act -> Critique -> Refine`).

Supports 4 production pipelines:
- **Pipeline A (Character Direct):** 3:2 landscape front 3/4 + back 3/4 tactical character turnarounds.
- **Pipeline B (Character Staged):** Asset extraction -> base character (empty holster) -> loadout & parity pass.
- **Pipeline C (Weapon Studio):** Isolated 3/4 Front-Right or Front-Left firearm renders on a seamless white-grey sweep.
- **Pipeline D (Firearm Catalog):** Standardized studio weapon sheets with 2 spare magazines (1 full, 1 empty), loose caliber rounds, and `[Weapon Name] Platform` header.

## Prerequisites
- **Python 3.11+**
- A **Google AI Studio API key** (`GEMINI_API_KEY`)
- Any Agent Skills-compatible CLI: **GitHub Copilot CLI**, **Claude Code CLI**, **Gemini CLI**, or **Antigravity CLI** *(optional—pure Python execution is also supported)*

## Quickstart

### 1. Clone & Install
```bash
git clone https://github.com/<your-username>/turnaround-studio.git
cd turnaround-studio

python -m venv .venv
source .venv/bin/activate      # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure API Key
```bash
cp .env.example .env           # Windows PowerShell: copy .env.example .env
```
Open `.env` and paste your `GEMINI_API_KEY`.

### 3. Run Your First Asset (Interactive CLI Mode)
1. Create a folder under `jobs/` with a `refs/` subfolder (e.g., `jobs/op_01/refs/`).
2. Drop your reference images inside `refs/` (character angles, primary rifle, sidearm, backpack).
3. Open **Copilot CLI**, **Claude Code**, **Gemini CLI**, or **Antigravity CLI** in the repo root and run:
```text
/turnaround jobs/op_01 "remove US flags, night mountain base, swap to DDM4"
```
*(If your CLI does not auto-complete slash commands, type: `Run the turnaround skill on jobs/op_01`.)*
4. Answer the quick interview questions. The harness will generate `reference_spec.json`, run up to 3 automated critique/edit iterations, and save `final.png` + `audit_log.json`.

### 4. Fallback Mode (No AI CLI)
Place a `job_config.json` inside `jobs/op_01/` and run the harness directly:
```bash
python scripts/harness.py jobs/op_01
```

## Limitations
- Pipeline B is a single generate/critique loop; the staged extract -> base character -> loadout passes are not automated yet.
- Image generation needs a billed Gemini API project; the free tier has no image quota.
- The three `SKILL.md` copies (`.agents/`, `.claude/`, `.gemini/antigravity/`) must stay byte-identical; `scripts/test_harness_offline.py` checks this.
