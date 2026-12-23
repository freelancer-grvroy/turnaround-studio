"""Shared helpers for the turnaround-studio harness."""
import base64
import datetime
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml
from dotenv import load_dotenv
from google import genai
from google.genai import types

ROOT = Path(__file__).resolve().parent.parent
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}

load_dotenv(ROOT / ".env")


REQUEST_TIMEOUT_MS = 180_000  # a hung Gemini call must fail, not block the run forever
OPENROUTER_BACKOFF = (5, 15, 30)  # seconds between tries
OVERRIDES: dict[str, str] = {}  # per-job settings from job_config["models"], keyed like the env vars
THINKING_LEVELS = ("MINIMAL", "LOW", "MEDIUM", "HIGH")


class ProviderUnavailable(RuntimeError):
    """A model/provider is down, rate-limited or returned unusable output; another one may work."""


OPENROUTER_FALLBACKS = ("nvidia/nemotron-3.5-super-vl:free", "google/gemma-4-31b-it:free",
                        "google/gemma-4-26b-a4b-it:free")


class CreditsDepleted(RuntimeError):
    """The provider says the account has no credit left (HTTP 402)."""


def is_out_of_credits(e: Exception) -> bool:
    return isinstance(e, CreditsDepleted) or getattr(e, "code", None) == 402


def set_models(models: dict | None) -> None:
    """Apply job_config["models"], e.g. {"planner": {"provider": "openrouter", "model": "x:free", "thinking": "low"}}."""
    OVERRIDES.clear()
    for stage, spec in (models or {}).items():
        for key in ("model", "provider", "thinking"):
            if spec.get(key):
                OVERRIDES[f"{stage.upper()}_{key.upper()}"] = str(spec[key])
        if spec.get("votes"):
            OVERRIDES[f"{stage.upper()}_VOTES"] = str(spec["votes"])
        if spec.get("fallbacks"):
            OVERRIDES[f"{stage.upper()}_FALLBACKS"] = ",".join(spec["fallbacks"])


def setting(name: str, default: str = "") -> str:
    """Job override first, then the environment (.env), then the default."""
    return OVERRIDES.get(name) or os.getenv(name) or default


def model(name: str) -> str:
    """Model id (PLANNER_MODEL / IMAGE_MODEL / CRITIC_MODEL); defaults match .env.example."""
    defaults = {"PLANNER_MODEL": "gemini-4-neon", "IMAGE_MODEL": "gemini-3-pro-image",
                "CRITIC_MODEL": "gemini-3.6-flash"}
    return setting(name) or defaults[name]


# shortcut: prices copied from ai.google.dev/gemini-api/docs/pricing on 2026-12-08 (standard tier, 1K images);
# refresh when they change. Unlisted models show as unpriced instead of $0. Real billing lives in AI Studio.
PRICES = {  # USD per 1M tokens: "in" = input, "out" = text + thinking output; "img" = per generated image
    "gemini-4-neon": {"in": 3.0, "out": 15.0},
    "gemini-3-pro-image": {"in": 2.0, "out": 12.0, "img": 0.134},
    "gemini-3.1-flash-image": {"in": 0.5, "out": 3.0, "img": 0.067},
    "gemini-3.5-flash-lite": {"in": 0.30, "out": 2.50},
    # 3.6 Flash is $0.75/$3.75 until 2026-12-31; the 2027 list price is used so estimates stay safe. 3.5 Flash is routed to it.
    "gemini-3.6-flash": {"in": 1.50, "out": 7.50},
    "gemini-3.5-flash": {"in": 1.50, "out": 7.50},
    "gemini-nano-banana-3": {"in": 1.5, "out": 7.5, "img": 0.0336},
    "gemini-3.1-flash-lite-image": {"in": 0.25, "out": 1.5, "img": 0.0336},
}
USAGE: list[dict] = []  # one row per API call in the current run


def record_usage(stage: str, model_id: str, resp) -> None:
    u = getattr(resp, "usage_metadata", None)
    images = sum(1 for p in (getattr(resp, "parts", None) or [])
                 if getattr(getattr(p, "inline_data", None), "data", None))
    details = getattr(u, "candidates_tokens_details", None) or []
    text_out = sum(d.token_count or 0 for d in details if getattr(d.modality, "name", str(d.modality)) == "TEXT")
    if not details and not images:
        text_out = getattr(u, "candidates_token_count", 0) or 0
    USAGE.append({"stage": stage, "model": model_id, "images": images,
                  "prompt_tokens": getattr(u, "prompt_token_count", 0) or 0,
                  "thinking_tokens": getattr(u, "thoughts_token_count", 0) or 0,
                  "text_output_tokens": text_out})


def estimate_cost(row: dict) -> float | None:
    if row["model"].endswith(":free"):  # OpenRouter free variants
        return 0.0
    p = PRICES.get(row["model"])
    if not p:
        return None
    tokens = row["prompt_tokens"] * p["in"] + (row["thinking_tokens"] + row["text_output_tokens"]) * p["out"]
    return tokens / 1e6 + row["images"] * p.get("img", 0)


SPEND_LOG = Path(__file__).resolve().parent.parent / "jobs" / ".spend.jsonl"  # one line per run, git-ignored with jobs/


class BudgetExceeded(RuntimeError):
    """DAILY_BUDGET_USD would be exceeded by continuing."""


def run_cost() -> float:
    """Estimated cost so far of the current run (unpriced models count as 0)."""
    return sum(c for c in (estimate_cost(r) for r in USAGE) if c is not None)


def spent_today() -> float:
    if not SPEND_LOG.is_file():
        return 0.0
    today, total = datetime.date.today().isoformat(), 0.0
    for line in SPEND_LOG.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue  # a torn line must not block runs
        if row.get("date") == today:
            total += row.get("cost_usd", 0.0)
    return total


def check_budget() -> None:
    """Raise BudgetExceeded when DAILY_BUDGET_USD (env) is set and today's estimated spend has reached it."""
    raw = os.getenv("DAILY_BUDGET_USD")
    if not raw:
        return
    try:
        cap = float(raw)
    except ValueError:
        raise SystemExit(f"DAILY_BUDGET_USD must be a number, got {raw!r}")
    spent = spent_today() + run_cost()
    if spent >= cap:
        raise BudgetExceeded(f"~${spent:.2f} spent today of the ${cap:.2f} DAILY_BUDGET_USD cap (estimates only)")


def write_usage(path: Path) -> None:
    rows = [{**r, "est_cost_usd": estimate_cost(r)} for r in USAGE]
    priced = [r["est_cost_usd"] for r in rows if r["est_cost_usd"] is not None]
    images, total, unpriced = sum(r["images"] for r in rows), round(sum(priced), 4), len(rows) - len(priced)
    Path(path).write_text(json.dumps({
        "calls": rows, "images": images, "estimated_cost_usd": total, "calls_without_price": unpriced,
        "note": "estimate from PRICES in scripts/utils.py; real billing is in AI Studio"}, indent=2), encoding="utf-8")
    SPEND_LOG.parent.mkdir(parents=True, exist_ok=True)
    with SPEND_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"date": datetime.date.today().isoformat(), "job": Path(path).parent.name,
                            "cost_usd": total, "images": images}) + "\n")
    print(f"usage: {len(rows)} calls, {images} image(s), ~${total:.2f} est." +
          (f" ({unpriced} call(s) unpriced)" if unpriced else ""))


def is_timeout(e: Exception) -> bool:
    return isinstance(e, TimeoutError) or any("Timeout" in c.__name__ for c in type(e).__mro__)


def generate(client, stage: str, **kwargs):
    """client.models.generate_content plus a usage row for usage.json."""
    try:
        resp = client.models.generate_content(**kwargs)
    except Exception as e:
        if not is_timeout(e):  # the SDK's HTTP library (httpx or requests) is not a direct dependency
            raise
        raise ProviderUnavailable(f"{kwargs['model']}: no answer within {REQUEST_TIMEOUT_MS // 1000}s") from e
    record_usage(stage, kwargs["model"], resp)
    return resp


def _openrouter_json(stage: str, model_id: str, contents: list, schema) -> str:
    """Planner/critic call through OpenRouter's OpenAI-compatible API (stdlib only; needs OPENROUTER_API_KEY)."""
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise SystemExit("OPENROUTER_API_KEY is not set (add it to .env; free key at openrouter.ai/keys).")
    parts = [{"type": "text", "text": c} if isinstance(c, str) else
             {"type": "image_url", "image_url": {"url": f"data:{c.inline_data.mime_type};base64,"
                                                          f"{base64.b64encode(c.inline_data.data).decode()}"}}
             for c in contents]
    if schema:
        parts.append({"type": "text", "text": "Return ONLY a JSON object matching this JSON Schema:\n"
                                              + json.dumps(schema.model_json_schema())})
    body = {"model": model_id, "messages": [{"role": "user", "content": parts}],
            "response_format": {"type": "json_object"}}
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(),
                                 {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    for attempt in range(4):  # free models are often briefly unavailable upstream
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                data = json.load(r)
            break
        except urllib.error.HTTPError as e:
            detail = e.read()[:300].decode("utf-8", "replace")
            if e.code == 402:
                raise CreditsDepleted(f"OpenRouter: {detail}") from e
            if e.code in (429, 502, 503, 504) and attempt < 3:
                time.sleep(OPENROUTER_BACKOFF[attempt])
                continue
            if e.code in (400, 404, 413, 429, 502, 503, 504):  # this model cannot serve the call; another may
                raise ProviderUnavailable(f"{model_id}: HTTP {e.code} after {attempt + 1} tries: {detail[:160]}") from e
            raise RuntimeError(f"OpenRouter HTTP {e.code} for {model_id}: {detail}") from e
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < 3:
                time.sleep(OPENROUTER_BACKOFF[attempt])
                continue
            raise ProviderUnavailable(f"{model_id}: network error {e}") from e
    usage = data.get("usage") or {}
    reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    USAGE.append({"stage": stage, "model": model_id, "images": 0, "prompt_tokens": usage.get("prompt_tokens") or 0,
                  "thinking_tokens": reasoning,
                  "text_output_tokens": max((usage.get("completion_tokens") or 0) - reasoning, 0)})
    text = data["choices"][0]["message"]["content"] or ""
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())


def _openrouter_chain(stage: str, role: str, contents: list, schema) -> str:
    """Try the chosen model, then the fallbacks; one extra try per model covers invalid JSON."""
    mid, raw = model(f"{role.upper()}_MODEL"), setting(f"{role.upper()}_FALLBACKS")
    chain = [mid] + [m.strip() for m in (raw.split(",") if raw else OPENROUTER_FALLBACKS)
                     if m.strip() and m.strip() != mid]
    errs = []
    for m in chain:
        for _ in range(2):
            try:
                text = _openrouter_json(stage, m, contents, schema)
                json.loads(text)
            except ProviderUnavailable as e:
                errs.append(str(e))
                break
            except json.JSONDecodeError:
                errs.append(f"{m}: invalid JSON")
                continue
            if m != mid:
                print(f"note: {mid} unavailable, used fallback {m}")
            return text
    raise ProviderUnavailable("no free model could answer: " + " | ".join(errs))


def generate_json(client, stage: str, role: str, contents: list, schema=None) -> str:
    """Planner/critic call returning JSON text, on the provider chosen for this role (gemini or openrouter)."""
    mid, up = model(f"{role.upper()}_MODEL"), role.upper()
    if setting(f"{up}_PROVIDER", "gemini") == "openrouter":
        return _openrouter_chain(stage, role, contents, schema)
    cfg = types.GenerateContentConfig(response_mime_type="application/json",
                                      thinking_config=thinking_config(f"{up}_THINKING"),
                                      **({"response_schema": schema} if schema else {}))
    return generate(client, stage, model=mid, contents=contents, config=cfg).text


def thinking_config(env_name: str):
    """Optional cap on thinking tokens (billed as output). Unset env var = model default."""
    level = setting(env_name).upper()
    if not level:
        return None
    if level not in THINKING_LEVELS:
        raise SystemExit(f"{env_name} must be MINIMAL, LOW, MEDIUM or HIGH (got {level!r}).")
    return types.ThinkingConfig(thinking_level=level)


def get_client() -> genai.Client:
    if not os.getenv("GEMINI_API_KEY"):
        raise SystemExit("GEMINI_API_KEY is not set (copy .env.example to .env and fill it in).")
    version = os.getenv("GOOGLE_GENAI_API_VERSION")
    opts = types.HttpOptions(api_version=version, timeout=REQUEST_TIMEOUT_MS, retry_options=types.HttpRetryOptions(attempts=4, initial_delay=2.0))
    return genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=opts)


def load_ref_images(refs_dir: Path) -> list[tuple[str, types.Part]]:
    refs_dir = Path(refs_dir)
    if not refs_dir.is_dir():
        raise FileNotFoundError(f"refs folder not found: {refs_dir}")
    files = sorted(p for p in refs_dir.iterdir() if p.suffix.lower() in MIME)
    return [(p.name, types.Part.from_bytes(data=p.read_bytes(), mime_type=MIME[p.suffix.lower()]))
            for p in files]


def load_target_look(job: Path) -> list[tuple[str, types.Part]]:
    """Optional goal render: <job>/target_look.png|jpg|webp. Sent to generator and critic, not to the planner."""
    for ext in MIME:
        p = Path(job) / f"target_look{ext}"
        if p.is_file():
            return [("TARGET_LOOK" + ext, types.Part.from_bytes(data=p.read_bytes(), mime_type=MIME[ext]))]
    return []


def load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def image_part(path: Path) -> types.Part:
    path = Path(path)
    return types.Part.from_bytes(data=path.read_bytes(), mime_type=MIME.get(path.suffix.lower(), "image/png"))


def labeled_refs(ref_images: list[tuple[str, types.Part]]) -> list:
    """Interleave filename labels with image parts so the model can cite references by name."""
    out = []
    for name, part in ref_images:
        out += [f"Reference image: {name}", part]
    return out


def save_image_from_response(response, out_path: Path) -> Path:
    out_path = Path(out_path)
    for part in response.parts or []:
        inline = getattr(part, "inline_data", None)
        if inline and inline.data:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(inline.data)
            return out_path
    text = (getattr(response, "text", None) or "")[:300]
    raise RuntimeError(f"Image model returned no image part. Text returned: {text!r}")
