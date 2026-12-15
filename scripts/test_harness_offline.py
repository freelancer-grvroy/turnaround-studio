"""Offline checks: no API calls.  Run: python scripts/test_harness_offline.py"""
import json
import os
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

# usage rows, price estimate, optional thinking cap (fake client; no network)
from types import SimpleNamespace as NS
def resp(parts=(), text="", **u):
    return NS(parts=list(parts), text=text, usage_metadata=NS(
        prompt_token_count=u.get("p", 0), thoughts_token_count=u.get("t", 0),
        candidates_token_count=u.get("c", 0), candidates_tokens_details=None))
img_resp = resp([NS(inline_data=NS(data=b"x"))], p=1000)
class FakeClient:
    def __init__(self, r): self.r, self.calls = r, []
    @property
    def models(self): return self
    def generate_content(self, **kw): self.calls.append(kw); return self.r
plan_json = json.dumps({"reference_spec": {}, "assembled_prompt": "p"})
cfgA = {"pipeline": "A"}
refs1 = [("a.png", utils.image_part(Path(__file__)))]  # any bytes; the fake client ignores them
utils.USAGE.clear()
fc = FakeClient(resp(text=plan_json, p=1000, t=2000, c=500))
os.environ.pop("PLANNER_THINKING", None)
planner.build_spec_and_prompt(fc, cfgA, refs1, P)
assert fc.calls[0]["config"].thinking_config is None            # default behaviour unchanged
row = utils.USAGE[0]
assert row["stage"] == "plan" and row["thinking_tokens"] == 2000 and row["text_output_tokens"] == 500
assert abs(utils.estimate_cost(row) - (1000 * 3 + 2500 * 15) / 1e6) < 1e-9   # gemini-4-neon: $3 in, $15 out incl. thinking
os.environ["PLANNER_THINKING"] = "low"
planner.build_spec_and_prompt(fc, cfgA, refs1, P)
assert fc.calls[1]["config"].thinking_config.thinking_level == "LOW"
del os.environ["PLANNER_THINKING"]
img_row = {"model": "gemini-3-pro-image", "images": 2, "prompt_tokens": 1000, "thinking_tokens": 0, "text_output_tokens": 0}
assert abs(utils.estimate_cost(img_row) - (1000 * 2 / 1e6 + 2 * 0.134)) < 1e-9
assert utils.estimate_cost({**img_row, "model": "mystery-model"}) is None  # unpriced, not $0

# plan cache: unchanged inputs reuse the plan; config edit or --replan call the planner again
with tempfile.TemporaryDirectory() as d:
    job = Path(d); (job / "refs").mkdir()
    Image.new("RGB", (4, 4)).save(job / "refs" / "a.png")
    (job / "job_config.json").write_text(json.dumps({"pipeline": "A"}))
    with mock.patch.object(planner, "build_spec_and_prompt", return_value=({"k": 1}, "PROMPT")) as bp:
        for kw, calls in [({}, 1), ({}, 1), ({"replan": True}, 2)]:
            assert harness.run(job, 3, dry_run=True, client=object(), **kw) == 0 and bp.call_count == calls, (kw, bp.call_count)
        (job / "job_config.json").write_text(json.dumps({"pipeline": "A", "custom_notes": "changed"}))
        harness.run(job, 3, dry_run=True, client=object())
        assert bp.call_count == 3
        (job / "prompt.txt").write_text("HAND EDITED")            # a hand edit is kept while the key matches
        harness.run(job, 3, dry_run=True, client=object())
        assert bp.call_count == 3 and (job / "prompt.txt").read_text() == "HAND EDITED"

# 402 mid-loop: stop cleanly (exit 3), keep the best attempt, never write final.png
from google.genai import errors as genai_errors
with tempfile.TemporaryDirectory() as d:
    job = Path(d); (job / "refs").mkdir()
    Image.new("RGB", (4, 4)).save(job / "refs" / "a.png")
    (job / "job_config.json").write_text(json.dumps({"pipeline": "A"}))
    n402 = []
    def gen402(client, *a):
        if n402: raise genai_errors.ClientError(402, {"error": {"message": "credits depleted"}})
        n402.append(1)
        utils.record_usage("act", "gemini-3-pro-image", img_resp)
        return fake_gen(client, *a)
    with mock.patch.object(planner, "build_spec_and_prompt", return_value=({"k": 1}, "PROMPT")), \
         mock.patch.object(generator, "generate_initial", side_effect=gen402), \
         mock.patch.object(generator, "generate_surgical_edit", side_effect=gen402), \
         mock.patch.object(critic, "run_vision_critic", side_effect=lambda *a: critic.finalize(hard, A)):
        assert harness.run(job, 3, client=object()) == 3
    assert (job / "best.png").is_file() and not (job / "final.png").exists()
    assert json.loads((job / "usage.json").read_text())["images"] == 1  # usage is written even when a run stops

# per-job models: overrides win over env, validation, OpenRouter adapter (mocked network), 402 on any provider
import base64, io, urllib.error
utils.set_models({"planner": {"provider": "openrouter", "model": "x/y:free", "thinking": "low"}})
assert utils.model("PLANNER_MODEL") == "x/y:free" and utils.setting("PLANNER_PROVIDER") == "openrouter"
assert utils.thinking_config("PLANNER_THINKING").thinking_level == "LOW"
assert utils.model("CRITIC_MODEL") == "gemini-3.5-flash-lite"                      # other stages untouched
utils.set_models(None)
assert utils.model("PLANNER_MODEL") == "gemini-4-neon" and utils.setting("PLANNER_PROVIDER", "gemini") == "gemini"
assert harness.validate_config({"pipeline": "A", "models": {"image": {"provider": "openrouter"}}})   # image: gemini only
assert harness.validate_config({"pipeline": "A", "models": {"planner": {"thinking": "extreme"}}})
assert harness.validate_config({"pipeline": "A", "models": {"critic": {"provider": "openrouter", "model": "m:free", "thinking": "low"}}}) == []

class FakeHTTP(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): pass
sent = []
def fake_urlopen(req, timeout=0):
    sent.append(json.loads(req.data))
    return FakeHTTP(json.dumps({"choices": [{"message": {"content": "```json\n{\"ok\": true}\n```"}}],
                                "usage": {"prompt_tokens": 50, "completion_tokens": 30,
                                          "completion_tokens_details": {"reasoning_tokens": 10}}}).encode())
os.environ["OPENROUTER_API_KEY"] = "k"
utils.USAGE.clear()
png = Path(tempfile.mkdtemp()) / "i.png"; Image.new("RGB", (2, 2)).save(png)
with mock.patch("urllib.request.urlopen", fake_urlopen):
    out = utils._openrouter_json("critique", "a/b:free", ["hello", utils.image_part(png)], critic.Verdict)
assert json.loads(out) == {"ok": True}                                              # code fences stripped
parts = sent[0]["messages"][0]["content"]
assert parts[0] == {"type": "text", "text": "hello"} and parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
assert "JSON Schema" in parts[-1]["text"] and sent[0]["response_format"] == {"type": "json_object"}
r = utils.USAGE[0]; assert (r["prompt_tokens"], r["thinking_tokens"], r["text_output_tokens"]) == (50, 10, 20)
assert utils.estimate_cost(r) == 0.0                                                # :free models cost nothing
def http402(req, timeout=0):
    raise urllib.error.HTTPError(req.full_url, 402, "Payment Required", {}, io.BytesIO(b"no credits"))
with mock.patch("urllib.request.urlopen", http402):
    try: utils._openrouter_json("plan", "a/b", ["x"], None); raise AssertionError("expected CreditsDepleted")
    except utils.CreditsDepleted: pass
assert utils.is_out_of_credits(utils.CreditsDepleted("x")) and not utils.is_out_of_credits(ValueError("x"))
del os.environ["OPENROUTER_API_KEY"]

# browser form: token + host checks, state, save/merge, path traversal, run + log streaming (fake harness command)
import ui, threading, urllib.request as ur
with tempfile.TemporaryDirectory() as d:
    jobd = Path(d) / "job"; (jobd / "refs").mkdir(parents=True)
    Image.new("RGB", (4, 4)).save(jobd / "refs" / "a.png"); Image.new("RGB", (4, 4)).save(jobd / "v1.png")
    (jobd / "job_config.json").write_text(json.dumps({"pipeline": "C", "extra_critic_rules": [{"id": "r", "severity": "SOFT", "rule": "x"}]}))
    (jobd.parent / "secret.png").write_bytes(b"nope")
    srv, sess = ui.make_server(jobd, "tok", notes="from the user",
                               cmd=[sys.executable, "-c", "print('hello from harness')"])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    def call(path, body=None, token="tok", host=None):
        req = ur.Request(f"{base}{path}{'&' if '?' in path else '?'}t={token}", json.dumps(body).encode() if body is not None else None,
                         {"Host": host} if host else {})
        try:
            with ur.urlopen(req) as r: return r.status, r.read()
        except urllib.error.HTTPError as e: return e.code, e.read()
    assert call("/api/state", token="wrong")[0] == 403 and call("/api/state", host="evil.example")[0] == 403
    code, raw = call("/api/state"); st = json.loads(raw)
    assert st["refs"] == ["a.png"] and st["config"]["custom_notes"] == "from the user" and st["extra_rules"] == 1
    assert "gemini-nano-banana-3" in [m["model"] for m in st["catalog"]["image"]] and st["prices"]["gemini-nano-banana-3"]["img"]
    assert call("/ref/a.png")[0] == 200 and call("/img/v1.png")[0] == 200
    assert call("/ref/..%2Fsecret.png")[0] == 404 and call("/img/..%2Fsecret.png")[0] == 404
    assert call("/api/save", {"config": {"pipeline": "Z"}})[0] == 400
    ok = {"pipeline": "D", "weapon_studio": {"perspective": "front_right_3_4", "weapon_name": "SR-25", "caliber": "7.62x51mm"},
          "models": {"image": {"provider": "gemini", "model": "gemini-nano-banana-3"}}}
    assert call("/api/save", {"config": ok})[0] == 200
    saved = json.loads((jobd / "job_config.json").read_text())
    assert saved["models"]["image"]["model"] == "gemini-nano-banana-3" and saved["extra_critic_rules"][0]["id"] == "r"  # unedited keys kept
    assert call("/api/run", {"config": ok, "max_retries": 2})[0] == 200
    import time
    for _ in range(50):
        lg = json.loads(call("/api/log?from=0")[1])
        if not lg["running"]: break
        time.sleep(0.1)
    assert lg["lines"] == ["hello from harness"] and lg["code"] == 0 and lg["images"] == ["v1.png"]
    assert call("/api/done", {})[0] == 200
    time.sleep(0.2); srv.server_close()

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
