"""Offline checks: no API calls.  Run: python scripts/test_harness_offline.py"""
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import critic, generator, harness, planner, utils  # noqa: E402,F401
from PIL import Image  # noqa: E402

P = utils.ROOT / "prompts"
rules = utils.load_json(P / "critic_checklists.json")
assert set(rules) == {"A", "B", "C", "D"}
assert {"character", "weapon_studio"} <= set(utils.load_yaml(P / "modules.yaml"))
assert utils.load_yaml(P / "environments.yaml")["presets"]

# deterministic severity
A = rules["A"]
allpass = {"results": [{"id": r["id"], "severity": "SOFT", "status": "PASS", "note": ""} for r in A], "failed_deltas": []}
assert critic.finalize(allpass, A)["severity"] == "NONE"
soft = json.loads(json.dumps(allpass)); soft["results"][8]["status"] = "FAIL"   # gear_physics (SOFT)
assert critic.finalize(soft, A)["severity"] == "SOFT"
hard = json.loads(json.dumps(allpass)); hard["results"][0]["status"] = "FAIL"   # unified_canvas (HARD), LLM said SOFT
v = critic.finalize(hard, A)
assert v["severity"] == "HARD" and not v["all_passed"] and v["failed_deltas"]
assert critic.finalize({"results": [], "failed_deltas": []}, A)["severity"] == "HARD"  # unevaluated -> fail

# ref loading + loop with fakes: HARD -> reinitialize, SOFT -> surgical edit, then pass
with tempfile.TemporaryDirectory() as d:
    job = Path(d)
    (job / "refs").mkdir()
    Image.new("RGB", (4, 4)).save(job / "refs" / "b.png")
    Image.new("RGB", (4, 4)).save(job / "refs" / "a.jpg")
    (job / "refs" / "notes.txt").write_text("x")
    assert [n for n, _ in utils.load_ref_images(job / "refs")] == ["a.jpg", "b.png"]
    (job / "job_config.json").write_text(json.dumps({"pipeline": "A"}))

    def fake_gen(client, *a):
        out = a[-1]; Image.new("RGB", (4, 4)).save(out); return out
    seq = [critic.finalize(hard, A), critic.finalize(soft, A), critic.finalize(allpass, A)]
    calls = []
    with mock.patch.object(planner, "build_spec_and_prompt", return_value=({"k": 1}, "PROMPT")), \
         mock.patch.object(generator, "generate_initial", side_effect=lambda *a: calls.append("init") or fake_gen(*a)), \
         mock.patch.object(generator, "generate_surgical_edit", side_effect=lambda *a: calls.append("edit") or fake_gen(*a)), \
         mock.patch.object(critic, "run_vision_critic", side_effect=lambda *a: seq.pop(0)):
        assert harness.run(job, 3, client=object()) == 0
    assert calls == ["init", "init", "edit"] or calls == ["init", "edit", "edit"], calls
    assert (job / "final.png").is_file() and len(json.loads((job / "audit_log.json").read_text())) == 3

# best attempt: op_07's real numbers (v1: 1 SOFT, v2: 2 SOFT, v3: 1 SOFT) -> v1, not the latest v3
def att(n, *soft_fails):
    return {"attempt": n, "image": f"v{n}.png", "verdict": {"results": [
        {"id": i, "severity": "SOFT", "status": "FAIL", "note": ""} for i in soft_fails]}}
assert harness.best_attempt([att(1, "a"), att(2, "a", "b"), att(3, "a")])["attempt"] == 1
hard_att = att(1); hard_att["verdict"]["results"].append({"id": "h", "severity": "HARD", "status": "FAIL", "note": ""})
assert harness.best_attempt([hard_att, att(2, "a", "b")])["attempt"] == 2  # fewer HARD wins

# 402 mid-loop: stop cleanly (exit 3), keep the best attempt, never write final.png
from google.genai import errors as genai_errors
with tempfile.TemporaryDirectory() as d:
    job = Path(d); (job / "refs").mkdir()
    Image.new("RGB", (4, 4)).save(job / "refs" / "a.png")
    (job / "job_config.json").write_text(json.dumps({"pipeline": "A"}))
    n402 = []
    def gen402(client, *a):
        if n402: raise genai_errors.ClientError(402, {"error": {"message": "credits depleted"}})
        n402.append(1); return fake_gen(client, *a)
    with mock.patch.object(planner, "build_spec_and_prompt", return_value=({"k": 1}, "PROMPT")), \
         mock.patch.object(generator, "generate_initial", side_effect=gen402), \
         mock.patch.object(generator, "generate_surgical_edit", side_effect=gen402), \
         mock.patch.object(critic, "run_vision_critic", side_effect=lambda *a: critic.finalize(hard, A)):
        assert harness.run(job, 3, client=object()) == 3
    assert (job / "best.png").is_file() and not (job / "final.png").exists()

# config validation, unknown detection, aspect default, skill copies identical
assert harness.validate_config({"pipeline": "A"}) == []
assert harness.validate_config({"pipeline": "X"})
assert harness.validate_config({"pipeline": "D", "weapon_studio": {}})  # needs name + caliber
assert harness.validate_config({"pipeline": "D", "weapon_studio": {"weapon_name": "X", "caliber": "9mm"}}) == []
assert harness.validate_config({"pipeline": "C", "weapon_studio": {"grounding": "floating"}})
assert harness.aspect_ratio({"pipeline": "C"}) == "16:9" and harness.aspect_ratio({"pipeline": "A"}) == "3:2"
assert harness.unknown_fields({"a": {"b": "unknown", "c": "x"}, "d": "unknown"}) == ["a.b", "d"]
parity = next(r["rule"] for r in critic.load_rules("A", utils.ROOT / "prompts", {"weapon_mode": "weapon_in_hands"})
              if r["id"] == "dual_view_weapon_parity")
assert "held in the hands in BOTH views" in parity and "on the back is a FAIL" in parity

import hashlib
skills = [utils.ROOT / p / "SKILL.md" for p in (".agents/skills/turnaround", ".claude/skills/turnaround", ".gemini/antigravity/skills/turnaround")]
assert len({hashlib.sha256(p.read_bytes()).hexdigest() for p in skills}) == 1, "SKILL.md copies differ"
print("offline tests OK")
