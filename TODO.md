# TODO: Harness Improvements

One item a day. Tick the box when done. Suggested order is the numbering within each group, starting with **Quality**.

## Quality and reliability (start here)
- [ ] **Critic stress test:** run the critic on deliberately bad images (missing suppressor, wrong angle, cropped muzzle). If flash-lite passes any, switch `CRITIC_MODEL` to a stronger model.
  - Started: `scripts/eval_critic.py jobs/critic_labels.json --repeat 3` grades labelled saved renders and reports missed failures and false alarms. First result (3 renders of one job, 9 gradings, `gemini-3.5-flash-lite`): 21/21 known failures caught, 3 false alarms, and the verdict flips between repeats. `CRITIC_VOTES=3` majority voting is built but did not help (still 3 false alarms, same two rules), so the errors are systematic, not random. Describe-then-judge (the critic writes an `observation` per rule before its verdict) plus `gemini-3.6-flash` (default critic now; `gemini-3.5-flash` is deprecated and routed to it; flash-lite degenerates on the new prompt) lifted the catch rate to 24/27 on the first labelled set with no real false alarms; the remaining miss was `chest_pouches` on `final.png` (the critic claimed three pouches); rewriting that rule so the critic must count chest pouches and ignore belt pouches or ones hidden behind the rifle fixed it (29/30, 0 false alarms), but the rule was tuned on the same render it is scored on, so this needs unseen renders to confirm. Rule-writing lesson: ask for a count, say what does not count. The generic Pipeline A `primary_weapon_fidelity` rule was rewritten the same way (component by component, 'candidate vs reference'): 30/30, 0 false alarms, again on the same 3 renders. Pipeline C: `clean_extraction_and_grounding` now follows the job's `grounding` (bipod requested vs not; the old text said "no hallucinated bipods" even when a bipod was requested), and `camera_and_level_lock` and `attachment_and_finish_fidelity` use the observe-then-compare style. C labels (`jobs/critic_labels_c.json`, confirmed by the user for op_04/05/06; op_01 side profile and op_03 short suppressor are known-bad): the critic caught 6/6 known failures and gave no false alarms on the 4 good renders except one noisy flag (op_03 suppressor ratio, 1 of 3), after the camera rule was told to judge levelness from receiver, grip and floor contact, not the on-screen barrel slope (a level barrel from above looks tilted). A verdict that skips rules is now retried once. Still only 6 renders, 5 jobs. Pipeline D rules are still the old one-line style. Before that change, a stronger model alone did not fix it: both models catch the gross defects (missing backpack, skull mask) but miss subtle ones (curved vs straight magazine, hidden chest pouches in a render that looked fine to a human: flash caught them in 3 of 12 gradings, flash-lite in 0). Next: describe-then-judge (the critic writes what it sees per rule before deciding), more labelled cases (Pipeline C: tilt, bipod, floating weapon).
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
- [x] **Daily budget cap:** `DAILY_BUDGET_USD` stops runs (exit 5) using estimates logged in `jobs/.spend.jsonl`.

## Workflow
- [ ] **Batch mode:** `harness.py jobs/*` with a summary table at the end.
- [ ] **Run folders:** keep `runs/<timestamp>/` per attempt instead of overwriting `vN.png`.
- [ ] **Contact sheet:** HTML page with refs, result and critic verdict side by side.
- [ ] **Presets:** named job configs (e.g. "handgun catalog", "snowy outpost operator").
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
