"""CRITIQUE stage: vision critic with deterministic severity."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from google.genai import types
from pydantic import BaseModel

from utils import generate_json, image_part, labeled_refs, load_json, setting


class RuleResult(BaseModel):
    id: str
    observation: str = ""  # field order matters: the model writes what it sees BEFORE it decides the status
    severity: Literal["HARD", "SOFT"]
    status: Literal["PASS", "FAIL"]
    note: str = ""


class Verdict(BaseModel):
    all_passed: bool
    severity: Literal["NONE", "SOFT", "HARD"]
    results: list[RuleResult]
    failed_deltas: list[str]


def finalize(verdict: dict, rules: list[dict]) -> dict:
    """Deterministic severity: checklist severities win over the LLM's; unevaluated rules count as FAIL."""
    sev = {r["id"]: r["severity"] for r in rules}
    seen = {}
    for r in verdict.get("results", []):
        if r["id"] in sev:
            seen[r["id"]] = {**r, "severity": sev[r["id"]]}
    for rid, s in sev.items():
        seen.setdefault(rid, {"id": rid, "severity": s, "status": "FAIL", "note": "not evaluated by critic"})
    results = [seen[r["id"]] for r in rules]
    failed = [r for r in results if r["status"] == "FAIL"]
    deltas = list(verdict.get("failed_deltas", []))
    for r in failed:  # never leave a failed rule without an actionable fix
        if not any(r["id"] in d for d in deltas):
            deltas.append(f'{r["id"]}: {r["note"] or next(x["rule"] for x in rules if x["id"] == r["id"])}')
    severity = "HARD" if any(r["severity"] == "HARD" for r in failed) else ("SOFT" if failed else "NONE")
    return {"all_passed": not failed, "severity": severity, "results": results,
            "failed_deltas": deltas if failed else []}


# The checklist's "held in hands, or on back" wording let the critic pick the wrong branch.
PARITY = {
    "weapon_in_hands": "The one rifle is held in the hands in BOTH views, trigger finger off the trigger. In the back "
                       "view it is correct for the body to hide most of it, with the barrel showing past the body. "
                       "Any rifle slung or mounted on the back is a FAIL.",
    "rifle_on_back": "The one rifle is mounted on the back in BOTH views and the hands are empty.",
}


# Pipeline C: the grounding the job asked for decides whether a bipod belongs in the picture.
NO_PROPS = "No hands, operators, cases or UI icons remain anywhere in the frame. "
GROUNDING = {
    "bipod": NO_PROPS + "The weapon rests on its deployed bipod, which was requested, so it must be present with both legs "
             "touching the floor and a contact shadow; nothing else supports it.",
    "grip_and_mag": NO_PROPS + "The weapon is supported only by its pistol grip and magazine base, with a contact shadow "
                    "under the contact points. It does not float. A bipod is a FAIL unless the references show one.",
}


def load_rules(pipeline: str, prompts_dir: Path, job_config: dict | None = None) -> list[dict]:
    job = job_config or {}
    rules = load_json(Path(prompts_dir) / "critic_checklists.json")[pipeline.upper()]
    text = PARITY.get(job.get("weapon_mode"))
    if text:
        if not job.get("include_front_sling"):
            text += " No front sling strap."
        rules = [{**r, "rule": text} if r["id"] == "dual_view_weapon_parity" else r for r in rules]
    ground = GROUNDING.get((job.get("weapon_studio") or {}).get("grounding"))
    if ground:
        rules = [{**r, "rule": ground} if r["id"] == "clean_extraction_and_grounding" else r for r in rules]
    return rules + job.get("extra_critic_rules", [])  # per-job rules, e.g. suppressor length


def critic_votes() -> int:
    raw = setting("CRITIC_VOTES", "1")
    if not raw.isdigit() or int(raw) not in (1, 3, 5):
        raise SystemExit(f"CRITIC_VOTES must be 1, 3 or 5, got {raw!r}")
    return int(raw)


def merge_votes(verdicts: list[dict], rules: list[dict]) -> dict:
    """Majority vote per rule: FAIL only if more than half of the verdicts fail it (an omitted rule is a FAIL vote)."""
    n, results, fail_sets = len(verdicts), [], []
    for v in verdicts:
        by_id = {r["id"]: r for r in v["results"]}
        fail_sets.append({r["id"] for r in rules if by_id.get(r["id"], {}).get("status", "FAIL") == "FAIL"})
    consensus = {r["id"] for r in rules if sum(r["id"] in f for f in fail_sets) * 2 > n}
    for rule in rules:
        rid = rule["id"]
        if rid in consensus:
            notes = [x["note"] for v in verdicts for x in v["results"] if x["id"] == rid and x["status"] == "FAIL" and x["note"]]
            results.append({"id": rid, "severity": rule["severity"], "status": "FAIL", "note": notes[0] if notes else ""})
        else:
            results.append({"id": rid, "severity": rule["severity"], "status": "PASS", "note": ""})
        results[-1]["observation"] = next((x.get("observation", "") for v in verdicts for x in v["results"]
                                           if x["id"] == rid and (x["status"] == "FAIL") == (rid in consensus)), "")
    same = next((v for v, f in zip(verdicts, fail_sets) if f == consensus), None)  # its fix text matches the verdict
    deltas = list(same["failed_deltas"]) if same else []
    return {"all_passed": not consensus, "severity": "NONE", "results": results, "failed_deltas": deltas}


def run_vision_critic(client, pipeline: str, reference_spec: dict,
                      ref_images: list[tuple[str, types.Part]], candidate_path: Path,
                      prompts_dir: Path, job_config: dict | None = None) -> dict:
    rules = load_rules(pipeline, prompts_dir, job_config)
    contents = [
        "You are a strict visual QA critic. Judge the CANDIDATE image against each rule below and the reference_spec. "
        "For every rule, FIRST write `observation`: literally what is visible in the CANDIDATE for that rule "
        "(counts, shapes, sides, positions, what is hidden) and what the reference images and reference_spec show for "
        "the same thing. THEN set status by comparing the two: if the observation shows any difference the rule "
        "asks about (for example a curved magazine where the reference is straight, or 0 visible items where the "
        "reference shows 3), the status is FAIL. Never write PASS without an observation. For failures also put a "
        "concise reason in note and specific, actionable fix instructions in failed_deltas. Judge only what is visible.",
        "Requested job settings (the camera angle/perspective here is binding; a candidate that copies the reference's "
        "own angle instead of the requested one FAILS the camera rule unless perspective is pose_matched):\n"
        f"{json.dumps(job_config or {}, indent=2)}",
        *(["TARGET_LOOK is the goal render. Compare the candidate with it component by component as well as with the "
           "references: overall layout and every part must match it, and where it differs from the other references the "
           "TARGET_LOOK wins."] if any(n.startswith("TARGET_LOOK") for n, _ in ref_images) else []),
        f"reference_spec:\n{json.dumps(reference_spec, indent=2)}",
        f"Rules:\n{json.dumps(rules, indent=2)}",
        *labeled_refs(ref_images), "CANDIDATE image:", image_part(candidate_path)]
    def one(_):
        for _try in range(2):  # a verdict that skips rules is a glitch, not a failure: ask once more
            v = Verdict.model_validate_json(generate_json(client, "critique", "critic", contents, Verdict)).model_dump()
            if {r["id"] for r in rules} <= {r["id"] for r in v["results"]}:
                break
        return v

    votes = critic_votes()
    if votes == 1:
        return finalize(one(0), rules)
    with ThreadPoolExecutor(votes) as pool:  # the calls are independent, so run them side by side
        return finalize(merge_votes(list(pool.map(one, range(votes))), rules), rules)
