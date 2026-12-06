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

## Run Your First Asset

1. Create `jobs/op_01/refs/` and drop reference images in it (character angles, primary rifle, sidearm, backpack).
2. In an AI CLI (Copilot, Claude Code, Gemini, Antigravity) at the repo root:
   `/turnaround jobs/op_01 "remove US flags, night mountain base, swap to DDM4"`
   (or: `Run the turnaround skill on jobs/op_01`). Answer the interview; the harness writes `reference_spec.json`, runs up to 3 critique/edit iterations, and saves `final.png` + `audit_log.json`.

### Fallback (no AI CLI)
Put a `job_config.json` in `jobs/op_01/` and run `python scripts/harness.py jobs/op_01`.
