# Changelog

## 1.0.0-rc1 (unreleased)
- Pipelines A (character turnaround) and C (weapon studio) with a Plan, Act, Critique, Refine loop; D (catalog sheet) is beta; B runs as a single pass.
- Browser form (`scripts/ui.py`), per-job models (Gemini or OpenRouter), plan cache, usage log and daily budget cap, timeouts and clean exit codes (3 credits, 4 provider down, 5 budget).
- Critic: observe-then-compare rules, per-job `extra_critic_rules`, optional majority vote, labelled eval (`scripts/eval_critic.py`).
- `holster_position` (thigh or hip), optional `target_look.png` goal render, stock-type check.
- Packaging for marketplaces: `python scripts/package_skill.py`.
