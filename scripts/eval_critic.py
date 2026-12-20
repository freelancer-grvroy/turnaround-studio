#!/usr/bin/env python3
"""Measure the critic against labelled renders: which known-bad rules does it miss, which good ones does it flag?

Usage: python scripts/eval_critic.py jobs/critic_labels.json [--repeat 2]
Labels file (keep it under jobs/, which is git-ignored, because the images are yours):
  {"cases": [{"job": "op_07", "image": "run1/v1.png", "expect_fail": ["backpack_present"], "note": "no backpack"}]}
`expect_fail` lists the rule ids a human says FAIL; every other rule is expected to PASS, except ids in an optional
`ignore` list (rules the labeller could not judge).
Each case uses that job's CURRENT job_config.json, reference_spec.json and refs/, so rule changes are tested.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import critic  # noqa: E402
import harness  # noqa: E402
import utils  # noqa: E402


def evaluate(labels: Path, client, repeat: int = 1) -> dict:
    root, rows = labels.parent, []
    for case in utils.load_json(labels)["cases"]:
        job = root / case["job"]
        cfg = utils.load_json(job / "job_config.json")
        spec = utils.load_json(job / "reference_spec.json")
        refs = utils.load_ref_images(job / "refs")
        utils.set_models(cfg.get("models"))
        for _ in range(repeat):
            utils.check_budget()
            v = critic.run_vision_critic(client, cfg["pipeline"].upper(), spec, refs, job / case["image"],
                                         harness.PROMPTS, cfg)
            failed = {r["id"] for r in v["results"] if r["status"] == "FAIL"} - set(case.get("ignore", []))
            want = set(case.get("expect_fail", []))
            rows.append({"case": f'{case["job"]}/{case["image"]}', "missed": sorted(want - failed),
                         "false_alarm": sorted(failed - want), "caught": sorted(want & failed),
                         "notes": {r["id"]: r["note"] for r in v["results"] if r["id"] in failed - want},
                         "saw": {r["id"]: r.get("observation", "") for r in v["results"] if r["id"] in want - failed}})
    utils.set_models(None)
    expected = sum(len(r["caught"]) + len(r["missed"]) for r in rows)
    caught = sum(len(r["caught"]) for r in rows)
    return {"rows": rows, "expected_fails": expected, "caught": caught,
            "false_alarms": sum(len(r["false_alarm"]) for r in rows)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("labels", type=Path)
    ap.add_argument("--repeat", type=int, default=1, help="grade each case this many times (the critic is not deterministic)")
    a = ap.parse_args()
    utils.USAGE.clear()
    try:
        res = evaluate(a.labels, utils.get_client(), a.repeat)
    except utils.BudgetExceeded as e:
        sys.exit(f"stopped: {e}")
    for r in res["rows"]:
        print(f'{r["case"]}: caught {r["caught"] or "-"} | MISSED {r["missed"] or "-"} | false alarms {r["false_alarm"] or "-"}')
        for rid, note in r["notes"].items():
            print(f"    false alarm {rid}: {note[:300]}")
        for rid, saw in r["saw"].items():
            print(f"    missed {rid}, critic saw: {saw[:300]}")
    print(f'\ncaught {res["caught"]}/{res["expected_fails"]} known failures, {res["false_alarms"]} false alarm(s)')
    if utils.USAGE:
        utils.write_usage(a.labels.parent / "critic_eval_usage.json")


if __name__ == "__main__":
    main()
