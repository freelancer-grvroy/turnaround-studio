#!/usr/bin/env python3
"""Plan -> Act -> Critique -> Refine loop.  Usage: python scripts/harness.py <job_folder> [--max-retries 3] [--dry-run]"""
import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import critic  # noqa: E402
import generator  # noqa: E402
import planner  # noqa: E402
import utils  # noqa: E402
from google.genai import errors as genai_errors  # noqa: E402

PROMPTS = utils.ROOT / "prompts"


RATIOS = {"1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"}
WEAPON_MODES = {"weapon_in_hands", "rifle_on_back", "empty_hands"}
PERSPECTIVES = {"front_right_3_4", "front_left_3_4", "pose_matched"}
GROUNDINGS = {"grip_and_mag", "bipod", "pose_matched"}


def aspect_ratio(cfg: dict) -> str:
    return cfg.get("aspect_ratio") or ("3:2" if cfg["pipeline"].upper() in ("A", "B") else "16:9")


def validate_config(cfg: dict) -> list[str]:
    """Return a list of problems with job_config.json (empty = valid)."""
    errs = []
    p = str(cfg.get("pipeline", "")).upper()
    if p not in ("A", "B", "C", "D"):
        return [f'pipeline must be A, B, C or D (got {cfg.get("pipeline")!r})']
    if cfg.get("aspect_ratio") and cfg["aspect_ratio"] not in RATIOS:
        errs.append(f'aspect_ratio {cfg["aspect_ratio"]!r} not one of {sorted(RATIOS)}')
    if p in ("A", "B") and cfg.get("weapon_mode") and cfg["weapon_mode"] not in WEAPON_MODES:
        errs.append(f'weapon_mode must be one of {sorted(WEAPON_MODES)}')
    if cfg.get("holster_position") not in (None, "thigh", "hip"):
        errs.append('holster_position must be "thigh" or "hip"')
    if p in ("C", "D"):
        ws = cfg.get("weapon_studio") or {}
        if ws.get("perspective") and ws["perspective"] not in PERSPECTIVES:
            errs.append(f'weapon_studio.perspective must be one of {sorted(PERSPECTIVES)}')
        if ws.get("grounding") and ws["grounding"] not in GROUNDINGS:
            errs.append(f'weapon_studio.grounding must be one of {sorted(GROUNDINGS)}')
        if p == "D":
            for k in ("weapon_name", "caliber"):
                if not ws.get(k):
                    errs.append(f"weapon_studio.{k} is required for pipeline D")
    for stage, spec in (cfg.get("models") or {}).items():
        if stage not in ("planner", "image", "critic") or not isinstance(spec, dict):
            errs.append(f'models.{stage} must be planner, image or critic with an object value')
            continue
        provider = spec.get("provider", "gemini")
        if provider not in ("gemini", "openrouter") or (stage == "image" and provider != "gemini"):
            errs.append(f"models.{stage}.provider {provider!r} is not supported "
                        f"({'gemini' if stage == 'image' else 'gemini or openrouter'})")
        if spec.get("votes") is not None and (stage != "critic" or spec["votes"] not in (1, 3, 5)):
            errs.append("models.critic.votes must be 1, 3 or 5 (and only applies to the critic)")
        if spec.get("fallbacks") is not None and not (isinstance(spec["fallbacks"], list)
                                                       and all(isinstance(m, str) for m in spec["fallbacks"])):
            errs.append(f"models.{stage}.fallbacks must be a list of model ids")
        if spec.get("thinking") and str(spec["thinking"]).upper() not in utils.THINKING_LEVELS:
            errs.append(f"models.{stage}.thinking must be one of {utils.THINKING_LEVELS}")
    return errs


def unknown_fields(spec, path="") -> list[str]:
    """Paths in reference_spec whose value is 'unknown' (the references did not show it)."""
    if isinstance(spec, dict):
        return [u for k, v in spec.items() for u in unknown_fields(v, f"{path}{k}.")]
    return [path.rstrip(".")] if isinstance(spec, str) and spec.strip().lower() == "unknown" else []


PROVIDER_MSG = "stopped: the model provider is unavailable ({}). Rerun later, or pick another model in the form."
BUDGET_MSG = "stopped: {}. Raise DAILY_BUDGET_USD in .env or wait until tomorrow."
CREDITS_MSG = "stopped: API credits are depleted (HTTP 402). Top up (Gemini: https://ai.studio/projects, OpenRouter: openrouter.ai/credits) or pick a free model, then rerun."


def best_attempt(log: list[dict]) -> dict:
    """Fewest HARD failures, then fewest SOFT, then the earliest attempt (fresh generations beat later edits)."""
    def key(a):
        fails = [r for r in a["verdict"]["results"] if r["status"] == "FAIL"]
        return (sum(r["severity"] == "HARD" for r in fails), len(fails), a["attempt"])
    return min(log, key=key)


def plan_key(cfg_path: Path, refs_dir: Path) -> str:
    """Hash of everything the plan depends on; if it matches, reference_spec.json and prompt.txt are reused."""
    h = hashlib.sha256()
    for text in (cfg_path.read_text(encoding="utf-8"), planner.INSTRUCTIONS, utils.model("PLANNER_MODEL"),
                 utils.setting("PLANNER_THINKING"), utils.setting("PLANNER_PROVIDER", "gemini"), (PROMPTS / "modules.yaml").read_text(encoding="utf-8"),
                 (PROMPTS / "environments.yaml").read_text(encoding="utf-8")):
        h.update(text.encode() + b"\0")
    for p in sorted(refs_dir.iterdir()):
        if p.suffix.lower() in utils.MIME:
            h.update(p.name.encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def run(job: Path, max_retries: int = 3, dry_run: bool = False, client=None, replan: bool = False) -> int:
    utils.USAGE.clear()
    try:
        return _run(job, max_retries, dry_run, client, replan)
    finally:
        utils.set_models(None)
        if utils.USAGE:  # written on every exit: pass, retry limit, 402, dry run
            utils.write_usage(Path(job) / "usage.json")


def _run(job: Path, max_retries: int, dry_run: bool, client, replan: bool) -> int:
    job = Path(job)
    cfg_path = job / "job_config.json"
    if not cfg_path.is_file():
        print(f"error: {cfg_path} not found", file=sys.stderr)
        return 2
    cfg = utils.load_json(cfg_path)
    problems = validate_config(cfg)
    if problems:
        print("error: invalid job_config.json:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 2
    utils.set_models(cfg.get("models"))
    try:
        utils.check_budget()
    except utils.BudgetExceeded as e:
        print(BUDGET_MSG.format(e), file=sys.stderr)
        return 5
    refs = utils.load_ref_images(job / "refs")
    if not refs:
        print(f"error: no .png/.jpg/.jpeg/.webp images in {job / 'refs'}", file=sys.stderr)
        return 2
    client = client or utils.get_client()

    spec_p, prompt_p, key_p = job / "reference_spec.json", job / "prompt.txt", job / "plan.key"
    key = plan_key(cfg_path, job / "refs")
    if not replan and spec_p.is_file() and prompt_p.is_file() and key_p.is_file() and key_p.read_text() == key:
        spec, prompt = json.loads(spec_p.read_text(encoding="utf-8")), prompt_p.read_text(encoding="utf-8")
        print("plan: reused (refs, config, templates unchanged; edits to prompt.txt are used; --replan to redo)")
    else:
        spec, prompt = planner.build_spec_and_prompt(client, cfg, refs, PROMPTS)
        spec_p.write_text(json.dumps(spec, indent=2), encoding="utf-8")
        prompt_p.write_text(prompt, encoding="utf-8")
        key_p.write_text(key)
    refs = refs + utils.load_target_look(job)
    unknown = unknown_fields(spec)
    if unknown:
        print(f"warning: references do not show: {', '.join(unknown)} (add refs or the model will invent them)")
    if dry_run:
        print("=== reference_spec ===\n" + json.dumps(spec, indent=2) + "\n=== prompt ===\n" + prompt)
        return 0

    pipeline, ratio = cfg["pipeline"].upper(), aspect_ratio(cfg)
    log, verdict, prev, memory, code, out = [], None, None, "", 1, None
    for n in range(1, max_retries + 1):
        out = job / f"v{n}.png"
        try:
            utils.check_budget()
            if prev is None or verdict["severity"] == "HARD":
                used = prompt + memory
                generator.generate_initial(client, used, refs, ratio, out)
            else:
                used = generator.locked_delta_prompt(verdict["failed_deltas"])
                generator.generate_surgical_edit(client, prev, refs, verdict["failed_deltas"], ratio, out)
            verdict = critic.run_vision_critic(client, pipeline, spec, refs, out, PROMPTS, cfg)
        except Exception as e:
            if utils.is_out_of_credits(e):
                print(CREDITS_MSG, file=sys.stderr)
                code = 3
            elif isinstance(e, utils.ProviderUnavailable):
                print(PROVIDER_MSG.format(e), file=sys.stderr)
                code = 4
            elif isinstance(e, utils.BudgetExceeded):
                print(BUDGET_MSG.format(e), file=sys.stderr)
                code = 5
            else:
                raise
            break
        log.append({"attempt": n, "prompt_or_delta": used, "verdict": verdict, "image": str(out)})
        (job / "audit_log.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
        print(f"attempt {n}: {verdict['severity']} ({sum(r['status'] == 'FAIL' for r in verdict['results'])} failed)")
        if verdict["all_passed"]:
            shutil.copyfile(out, job / "final.png")
            print(f"PASS -> {job / 'final.png'}")
            return 0
        prev = out
        if verdict["severity"] == "HARD":
            memory = "\n\nPREVIOUS_FAILURE_MEMORY (do not repeat these mistakes):\n" + \
                     "\n".join(f"- {d}" for d in verdict["failed_deltas"])

    if not log:
        if code in (3, 4, 5) and out is not None and out.exists():  # rendered but never graded
            shutil.copyfile(out, job / "best.png")
            print(f"The last render was not graded; saved for review: {job / 'best.png'}")
        return code
    best = best_attempt(log)
    shutil.copyfile(best["image"], job / "best.png")
    print(f"{'STOPPED' if code in (3, 4, 5) else 'FAILED'} after {len(log)} attempt(s). Failed checks on the best attempt (v{best['attempt']}):")
    for r in best["verdict"]["results"]:
        if r["status"] == "FAIL":
            print(f"  [{r['severity']}] {r['id']}: {r['note']}")
    print(f"Best attempt for human review: {job / 'best.png'}")
    return code


def main() -> None:
    ap = argparse.ArgumentParser(description="Turnaround Studio harness (Plan -> Act -> Critique -> Refine).")
    ap.add_argument("job_folder", type=Path, help="e.g. jobs/op_01 (needs job_config.json and refs/)")
    ap.add_argument("--max-retries", type=int, default=3)
    ap.add_argument("--dry-run", action="store_true", help="plan only: print spec + prompt, no image generation")
    ap.add_argument("--version", action="version", version=(Path(__file__).resolve().parent.parent / "VERSION").read_text().strip())
    ap.add_argument("--replan", action="store_true", help="ignore the cached plan and call the planner again")
    a = ap.parse_args()
    try:
        code = run(a.job_folder, a.max_retries, a.dry_run, replan=a.replan)
    except Exception as e:  # planner stage; mid-loop errors are handled inside run()
        if utils.is_out_of_credits(e):
            print(CREDITS_MSG, file=sys.stderr)
            code = 3
        elif isinstance(e, utils.ProviderUnavailable):
            print(PROVIDER_MSG.format(e), file=sys.stderr)
            code = 4
        else:
            raise
    sys.exit(code)


if __name__ == "__main__":
    main()
