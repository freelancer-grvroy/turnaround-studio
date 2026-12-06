# Known Gaps (to revisit)

Status after Phase 3. Phase 4 = live dry run & calibration.

## Not yet verified live
- No real Gemini call has ever run; all testing was offline with mocks.
- Default model names (`gemini-4-neon`, `gemini-3-pro-image`, `gemini-flash-lite`) are unconfirmed on the user's API key. A 404 means fix them in `.env`.
- `GEMINI_API_KEY` in `.env` not checked.
- `/turnaround` never launched in Claude Code, Gemini, Antigravity or Copilot CLI.
- Copilot CLI is assumed to read `.agents/skills/` (canonical copy); unconfirmed.
- `jobs/op_01/job_config.json` doesn't exist yet (only `refs/` with 3 screenshots).

## Inconsistencies
- Aspect ratio for Pipelines C/D: SKILL.md says `16:9`; `harness.py` fallback is `4:3`. SKILL.md value wins in practice. Pick one.
- Three SKILL.md copies must be kept byte-identical by hand (no sync script).

## Weak spots
- `job_config.json` is not schema-validated. Keys like `weapon_mode` and `weapon_studio.grounding` only work via the planner prompt; a bad value yields a poor prompt, not an error.
- Pipeline B (staged: extract backpack -> base character -> loadout pass) is only one generation loop in the harness; no multi-pass staging.
- Critic: rules the model omits count as FAIL (could cause spurious retries); `gemini-flash-lite` may be too weak for fine weapon-fidelity checks.
- Empty skill folders aren't an issue now, but `scripts/` has no `.gitkeep`-style guard against future emptiness.

## Git
- Commits are local only, never pushed. Commit messages carry a Co-Authored-By line; Phase 1 message has a trailing period vs. the spec.

## Phase 4 findings (2026-12-06)
- `models.list()` on the user's key: `gemini-4-neon` and `gemini-3-pro-image` exist; `gemini-flash-lite` does NOT (nearest: `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-2.5-flash-lite`). Fix `CRITIC_MODEL` in `.env`.
- First live `--dry-run` on `jobs/op_01` failed with 429 RESOURCE_EXHAUSTED: key is on the Free Tier, quota limit 0 for `gemini-4-neon`. Needs billing enabled on the AI Studio project (or a different planner model with free quota).
- Dry run used a throwaway `jobs/op_01/job_config.json` (pipeline A, night_mountain_base, strip US flags); jobs/ is git-ignored.
- Not pushed to GitHub: remote `origin` already points at `freelancer-grvroy/turnaround-studio`; push only after a live sheet passes.

## Free-tier probe (2026-12-06)
- Text models with free quota on the user's key: `gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`. `.env` now uses 3.5-flash (planner) and 3.5-flash-lite (critic). `gemini-4-neon`, `gemini-2.5-*` unavailable.
- ALL image models (`gemini-3-pro-image`, `gemini-3.1-flash-image`, `gemini-2.5-flash-image`, `gemini-3.1-flash-lite-image`) return 429 on free tier. Image generation needs API billing (pay-as-you-go; a Google AI Pro app subscription does not cover the API).
- Dry run with free models works. Observed: the planner prompt is much shorter than the templates (drops consistency rules, holster details, sheet layout wording) and the spec only saw a handgun (refs may lack the rifle/character angles). Tune planner instructions to keep template text verbatim.
