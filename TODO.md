# TODO: Harness Improvements

One item a day. Tick the box when done. Suggested order is the numbering within each group, starting with **Quality**.

## Quality and reliability (start here)
- [ ] **Critic stress test:** run the critic on deliberately bad images (missing suppressor, wrong angle, cropped muzzle). If flash-lite passes any, switch `CRITIC_MODEL` to a stronger model.
- [ ] **Pipeline A live run:** add character angles + rifle + sidearm refs to `jobs/op_02` and run it end to end.
- [x] **Retry on API errors:** backoff for 429 / 503 / SSL blips so a hiccup doesn't kill a run.
- [ ] **Pipeline B staged passes:** extract backpack -> base character (empty holster) -> loadout pass.
- [ ] **Pre-flight ref check:** planner reports missing required refs (rifle, character angles, holster) and stops to ask, instead of only warning.

- [x] **Browser form and per-job models:** `scripts/ui.py`, `models` in `job_config.json`, OpenRouter option for planner and critic.
- [ ] **Test free models:** compare OpenRouter free planner/critic against our saved renders before trusting them (needs an OPENROUTER_API_KEY).
- [ ] **Test `gemini-nano-banana-3`:** one render on a saved job versus `gemini-3-pro-image` (needs credits).

## Cost and speed
- [x] **Cache the plan:** skip the planner when refs and config are unchanged.
- [ ] **`--n 3` candidates:** generate several in parallel, critic picks the best.
- [ ] **Daily budget cap:** per-run tokens, images and estimated cost now go to `usage.json`; still need a daily cap that stops runs.

## Workflow
- [ ] **Batch mode:** `harness.py jobs/*` with a summary table at the end.
- [ ] **Run folders:** keep `runs/<timestamp>/` per attempt instead of overwriting `vN.png`.
- [ ] **Contact sheet:** HTML page with refs, result and critic verdict side by side.
- [ ] **Presets:** named job configs (e.g. "handgun catalog", "Breakpoint night base").
- [ ] **`--tweak` command:** `harness.py jobs/op_01 --tweak "make the light silver"` runs one locked-delta edit on `final.png`.

## Prompt and critic tuning
- [ ] **Measurable critic rules:** e.g. muzzle fully inside frame with a margin; feed lessons from failed runs back into `critic_checklists.json`.
- [ ] **Second critic pass:** open-ended "what looks wrong?" after the checklist passes.
- [ ] **Fixed `reference_spec` schema:** stable keys between runs.
- [ ] **Fix `{weapon_ref}` fill:** with no rifle ref, say "no reference, use the standard model's design" instead of quoting the job-config note.
- [ ] **Reword `SKILL.md` perspective options:** `pose_matched` is described as "handgun" only; clarify it copies the reference's own angle.

## Maintenance
- [ ] **`SKILL.md` sync script:** one command copies the canonical file to the other two paths (the offline test only detects drift).
- [ ] **Live smoke test:** one cheap real call confirming all three model names exist before a batch.
- [ ] **GitHub Actions:** run `scripts/test_harness_offline.py` on each push.
- [ ] **Publish decision:** confirm the public repo's example render (`examples/pistol_studio/`) is OK to keep public.
