#!/usr/bin/env python3
"""Plan -> Act -> Critique -> Refine loop.  Usage: python scripts/harness.py <job_folder> [--max-retries 3] [--dry-run]"""
import argparse
import json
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
    return errs


def unknown_fields(spec, path="") -> list[str]:
    """Paths in reference_spec whose value is 'unknown' (the references did not show it)."""
    if isinstance(spec, dict):
        return [u for k, v in spec.items() for u in unknown_fields(v, f"{path}{k}.")]
    return [path.rstrip(".")] if isinstance(spec, str) and spec.strip().lower() == "unknown" else []


CREDITS_MSG = "stopped: Gemini API credits are depleted (HTTP 402). Top up at https://ai.studio/projects and rerun."


def best_attempt(log: list[dict]) -> dict:
    """Fewest HARD failures, then fewest SOFT, then the earliest attempt (fresh generations beat later edits)."""
    def key(a):
        fails = [r for r in a["verdict"]["results"] if r["status"] == "FAIL"]
        return (sum(r["severity"] == "HARD" for r in fails), len(fails), a["attempt"])
    return min(log, key=key)


def run(job: Path, max_retries: int = 3, dry_run: bool = False, client=None) -> int:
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
    refs = utils.load_ref_images(job / "refs")
    if not refs:
        print(f"error: no .png/.jpg/.jpeg/.webp images in {job / 'refs'}", file=sys.stderr)
        return 2
    client = client or utils.get_client()

    spec, prompt = planner.build_spec_and_prompt(client, cfg, refs, PROMPTS)
    (job / "reference_spec.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
    (job / "prompt.txt").write_text(prompt, encoding="utf-8")
    unknown = unknown_fields(spec)
    if unknown:
        print(f"warning: references do not show: {', '.join(unknown)} (add refs or the model will invent them)")
    if dry_run:
        print("=== reference_spec ===\n" + json.dumps(spec, indent=2) + "\n=== prompt ===\n" + prompt)
        return 0

    pipeline, ratio = cfg["pipeline"].upper(), aspect_ratio(cfg)
    log, verdict, prev, memory, code = [], None, None, "", 1
    for n in range(1, max_retries + 1):
        out = job / f"v{n}.png"
        try:
            if prev is None or verdict["severity"] == "HARD":
                used = prompt + memory
                generator.generate_initial(client, used, refs, ratio, out)
            else:
                used = generator.locked_delta_prompt(verdict["failed_deltas"])
                generator.generate_surgical_edit(client, prev, refs, verdict["failed_deltas"], ratio, out)
            verdict = critic.run_vision_critic(client, pipeline, spec, refs, out, PROMPTS, cfg)
        except genai_errors.ClientError as e:
            if e.code != 402:
                raise
            print(CREDITS_MSG, file=sys.stderr)
            code = 3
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
        return code
    best = best_attempt(log)
    shutil.copyfile(best["image"], job / "best.png")
    print(f"{'STOPPED' if code == 3 else 'FAILED'} after {len(log)} attempt(s). Failed checks on the best attempt (v{best['attempt']}):")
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
    a = ap.parse_args()
    try:
        code = run(a.job_folder, a.max_retries, a.dry_run)
    except genai_errors.ClientError as e:  # planner stage; mid-loop 402s are handled inside run()
        if e.code != 402:
            raise
        print(CREDITS_MSG, file=sys.stderr)
        code = 3
    sys.exit(code)


if __name__ == "__main__":
    main()
