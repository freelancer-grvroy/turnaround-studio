"""CRITIQUE stage: vision critic with deterministic severity."""
import json
from pathlib import Path
from typing import Literal

from google.genai import types
from pydantic import BaseModel

from utils import image_part, labeled_refs, load_json, model


class RuleResult(BaseModel):
    id: str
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


def run_vision_critic(client, pipeline: str, reference_spec: dict,
                      ref_images: list[tuple[str, types.Part]], candidate_path: Path,
                      prompts_dir: Path, job_config: dict | None = None) -> dict:
    rules = load_json(Path(prompts_dir) / "critic_checklists.json")[pipeline.upper()]
    rules += (job_config or {}).get("extra_critic_rules", [])  # per-job rules, e.g. suppressor length
    contents = [
        "You are a strict visual QA critic. Judge the CANDIDATE image against each rule below and the reference_spec. "
        "For every rule return status PASS or FAIL (note: concise reason if FAIL). Put specific, actionable "
        "fix instructions for failures in failed_deltas. Judge only what is visible.",
        "Requested job settings (the camera angle/perspective here is binding; a candidate that copies the reference's "
        "own angle instead of the requested one FAILS the camera rule unless perspective is pose_matched):\n"
        f"{json.dumps(job_config or {}, indent=2)}",
        f"reference_spec:\n{json.dumps(reference_spec, indent=2)}",
        f"Rules:\n{json.dumps(rules, indent=2)}",
        *labeled_refs(ref_images), "CANDIDATE image:", image_part(candidate_path)]
    resp = client.models.generate_content(
        model=model("CRITIC_MODEL"), contents=contents,
        config=types.GenerateContentConfig(response_mime_type="application/json",
                                           response_schema=Verdict))
    raw = Verdict.model_validate_json(resp.text).model_dump()
    return finalize(raw, rules)
