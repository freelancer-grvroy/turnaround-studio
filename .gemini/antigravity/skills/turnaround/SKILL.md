---
name: turnaround
description: Interactive 1-by-1 concept art turnaround and firearm studio generator. Scans a job reference folder, asks only missing customization questions, writes job_config.json, and runs the automated Plan -> Act -> Critique -> Refine Python harness.
---

# Turnaround Studio Interactive Skill

When invoked with a job folder path (e.g., `jobs/op_01`) and optional user notes:

## Step 1: Inspect the Job Folder
1. Verify `<job_folder>/refs/` exists and list all image files inside it (`.png`, `.jpg`, `.jpeg`, `.webp`).
2. If `<job_folder>/refs/` is missing or empty, stop and ask the user to drop their reference images there first.
3. Briefly note what reference images were detected (e.g., character angles, primary rifle, sidearm, backpack, or pose reference).

## Step 2: Collect the Settings
**Preferred: the browser form.** Run `python scripts/ui.py <job_folder> --notes "<the user's notes>"` in the background (project `.venv` Python if present). It opens a page with the questions below, a model picker for planner, image and critic with price hints, and it writes `<job_folder>/job_config.json`. Give the user the printed `UI:` URL, then wait for the process to exit. Its last line is `UI_RESULT {...}`:
- `ran: true`: the user already ran the harness from the form. Do not run it again; go to the reporting part of Step 4 using the files in the job folder.
- `saved: true, ran: false`: continue to Step 4 and run the harness.
- `saved: false`: the user closed the form without saving. Ask what they want.

**Fallback (no browser, SSH, or the form fails):** do the terminal interview below, then Step 3.

### Terminal interview (ask only what is missing)
Check the user's initial notes first. Only ask for details that were NOT already specified. Keep questions concise and grouped cleanly:

1. **Pipeline:**
   - `A`: Character Turnaround (Direct 3:2 Front 3/4 + Back 3/4)
   - `B`: Character Turnaround (single pass today; the staged extract -> base character -> loadout passes are planned)
   - `C`: Weapon Studio Extraction (White-Grey Sweep, Front-Right or Front-Left 3/4)
   - `D` (beta): Firearm Catalog Sheet (Sweep + 2 Spare Mags [1 full, 1 empty] + Caliber Rounds + Header)

2. **Pipeline-Specific Questions:**
   - **If Pipeline A or B:**
     - **Style Anchor:** `modern tactical military realism`, `gritty stealth thriller`, `cold-weather special operations realism`, `survival-adventure realism`, `urban tactical realism`, or custom text.
     - **Environment Preset:** `night_mountain_base`, `day_mountain_base`, `snowy_forest_outpost`, or custom.
     - **Primary Weapon Mode:** `weapon_in_hands` (Low-Ready), `rifle_on_back`, or `empty_hands` (Staged Pass 1).
     - **Holster & Sidearm:** Holster thigh (`dominant/right` vs `non-dominant/left`), whether the pistol has a suppressor (and its finish color, e.g., `dark grey`, `black`, `tan`).
     - **Cleanup / Overrides:** Any items to strip (`US flags`, `back-slung rifle`, `video play buttons`, `front sling strap`) or demographic/proportion notes (e.g., ethnicity, height, build).
   - **If Pipeline C or D:**
     - **Perspective:** `front_right_3_4` (25–30°), `front_left_3_4` (30–35°), or `pose_matched` (handgun).
     - **Grounding:** `grip_and_mag`, `bipod`, or `pose_matched`.
     - **Hardware / Add-ons:** Barrel length (e.g., `14-inch`, `20-inch`), sling color (or none), rubber recoil pad, optic/foregrip swaps, or platform architecture note (e.g., `bullpup AR`).
     - **If Pipeline D only:** Exact `weapon_name` (for `[Weapon Name] Platform` header) and exact `caliber` (e.g., `5.56x45mm`, `7.62x39mm`, `9mm`, `.45 ACP`).

## Step 3: Write `job_config.json` (terminal fallback only; the form does this itself)
Save the finalized configuration to `<job_folder>/job_config.json` using this schema:
```json
{
  "pipeline": "A",
  "aspect_ratio": "3:2",
  "style_anchor": "modern tactical military realism",
  "environment": "night_mountain_base",
  "weapon_mode": "weapon_in_hands",
  "include_front_sling": true,
  "holster_side": "dominant right",
  "holster_position": "thigh",
  "sidearm_suppressor": {
    "enabled": true,
    "color": "dark grey"
  },
  "strip_items": ["US flags", "back-slung rifle", "video play buttons"],
  "custom_notes": "",
  "weapon_studio": {
    "perspective": "front_right_3_4",
    "grounding": "grip_and_mag",
    "weapon_name": "",
    "caliber": "",
    "addons": []
  }
}
```

An optional `"models"` object overrides the models for this job, e.g. `{"planner": {"provider": "openrouter", "model": "google/gemma-4-26b-a4b-it:free", "thinking": "LOW"}, "image": {"model": "gemini-nano-banana-3"}}`. Stages are `planner`, `image`, `critic`; providers are `gemini` or `openrouter` (image: `gemini` only). Leave it out to use `.env`.

*(Set `aspect_ratio` to `"3:2"` for Pipelines A/B and `"16:9"` for Pipelines C/D unless the user specifies otherwise.)*

## Step 4: Execute the Python Harness

1. Run `python scripts/harness.py <job_folder>` (using the project's `.venv` Python if present).
2. Stream or summarize the output:
   * Report whether the job **PASSED** or hit the **3-retry circuit breaker**.
   * Show the exact path to `<job_folder>/final.png` (or `best.png`, the closest attempt; exit code 3 means API credits ran out, so tell the user to top up) and `<job_folder>/audit_log.json`.
   * If any checks failed on the final attempt, list the exact `failed_deltas` so the user can decide whether to run one manual follow-up tweak.
