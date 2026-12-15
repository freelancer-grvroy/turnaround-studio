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

**Browser form:** `/turnaround` opens a local page (`python scripts/ui.py jobs/op_01`) with the interview questions, a model picker for planner, image and critic with price hints, and Run buttons with a live log. It listens on 127.0.0.1 only. Use `--no-browser` to just print the URL. If it cannot open, the skill falls back to terminal questions.

**Models:** set them per job in the form (saved as `models` in `job_config.json`) or globally in `.env`. Planner and critic can use free OpenRouter models (`OPENROUTER_API_KEY`, 50 requests a day on free models, and prompts may be retained by some providers); images use Gemini models only. Models marked untested in the form have not been run in this repo, so compare a render before relying on one.

### 4. Fallback Mode (No AI CLI)
Place a `job_config.json` inside `jobs/op_01/` and run the harness directly:
```bash
python scripts/harness.py jobs/op_01
```

## Limitations
- Pipeline B is a single generate/critique loop; the staged extract -> base character -> loadout passes are not automated yet.
- Image generation needs a billed Gemini API project; the free tier has no image quota.
- The three `SKILL.md` copies (`.agents/`, `.claude/`, `.gemini/antigravity/`) must stay byte-identical; `scripts/test_harness_offline.py` checks this.

## Appendix: Working Sample (Pipeline C, suppressed pistol)

Files in [`examples/pistol_studio/`](examples/pistol_studio/): the `job_config.json` used, the planner's `prompt.txt`, and the resulting `final.png` (first-attempt pass, 1 image + 1 critic call). Reference screenshots are not included.

![Pipeline C result: Glock 19 Gen 5 with suppressor and weapon light, front-right 3/4](examples/pistol_studio/final.png)

**Setup:** create `jobs/op_01/refs/` and drop in 2-3 photos of the pistol (any angle; refs define identity, not pose), then copy the config:

```bash
mkdir -p jobs/op_01/refs            # add your reference images here
cp examples/pistol_studio/job_config.json jobs/op_01/job_config.json
```

**Config** (`front_right_3_4` forces the 3/4 angle; use `pose_matched` only to copy the reference's own angle):

```json
{"pipeline": "C", "aspect_ratio": "16:9",
 "strip_items": ["hands", "play button", "mute icon", "background"],
 "custom_notes": "Handgun studio extraction on white-grey sweep, keep suppressor and TLR-1 HL light.",
 "weapon_studio": {"perspective": "front_right_3_4", "grounding": "grip_and_mag", "addons": []}}
```

**Run, interactive** (Claude Code, Gemini, Antigravity or Copilot CLI in the repo root):

```text
/turnaround jobs/op_01 "pistol studio shot, front-right 3/4, keep suppressor and light, strip hands and play button"
```

**Run, direct:**

```bash
python scripts/harness.py jobs/op_01 --dry-run   # planner only: inspect reference_spec.json and prompt.txt
python scripts/harness.py jobs/op_01             # full Plan -> Act -> Critique -> Refine loop
```

**Outputs** in `jobs/op_01/`: `reference_spec.json`, `prompt.txt`, `v1.png`..`vN.png`, `audit_log.json`, and `usage.json` (calls, tokens incl. thinking, images and an estimated cost), `plan.key`, `final.png` on pass, `best.png` (the closest attempt) when it does not. The plan is cached: rerunning with unchanged refs, config and templates skips the planner (so the prompt you checked in a dry run is the one used, and hand edits to `prompt.txt` are kept); `--replan` forces a new one. Exit codes: `0` pass, `1` retry limit hit (review `best.png`), `2` bad config or missing refs, `3` API credits depleted.
