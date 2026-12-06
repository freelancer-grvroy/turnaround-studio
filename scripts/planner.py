"""PLAN stage: reference images + job config + templates -> reference_spec + assembled prompt."""
import json
from pathlib import Path

from google.genai import types

from utils import labeled_refs, load_yaml, model

INSTRUCTIONS = """You are the planner for a concept-art generation harness.
From the reference images, job config and prompt templates, return ONE JSON object with exactly two keys:

1. "reference_spec": the visual truth manifest extracted from the reference images. Include at least:
   character (ethnicity, build, likeness, outfit), firearm architecture (one of: bullpup, conventional AR, AK, SMG, handgun),
   optic/magnifier geometry, suppressor (present? finish color), weapon light finish, bipod type (or "none"),
   magazine profile and caliber, sidearm details, and "strip_items" (everything in the references that must NOT
   appear: US flags, play buttons, text overlays, back-slung rifles, etc.). Only state what you can see; use "unknown" otherwise.
2. "assembled_prompt": the final clean generation prompt, stitched from the templates below with every {placeholder}
   filled in. Include ONLY the modules relevant to the job config. No stale boilerplate: never mention a bipod unless
   grounding == "bipod", never mention a sling unless asked, no unfilled braces. Apply job_config overrides
   (environment preset, weapon swaps, strip requests) over what the references show.
Return JSON only."""


def build_spec_and_prompt(client, job_config: dict, ref_images: list[tuple[str, types.Part]],
                          prompts_dir: Path) -> tuple[dict, str]:
    prompts_dir = Path(prompts_dir)
    modules = load_yaml(prompts_dir / "modules.yaml")
    envs = load_yaml(prompts_dir / "environments.yaml")
    pipeline = str(job_config.get("pipeline", "")).upper()
    if pipeline not in ("A", "B", "C", "D"):
        raise ValueError(f'job_config["pipeline"] must be A, B, C or D (got {pipeline!r})')
    templates = modules["character"] if pipeline in ("A", "B") else modules["weapon_studio"]

    contents = [INSTRUCTIONS, *labeled_refs(ref_images),
                f"job_config:\n{json.dumps(job_config, indent=2)}",
                f"Prompt templates (pipeline {pipeline}):\n{json.dumps(templates, indent=2)}",
                f"Environment presets:\n{json.dumps(envs, indent=2)}"]
    resp = client.models.generate_content(
        model=model("PLANNER_MODEL"), contents=contents,
        config=types.GenerateContentConfig(response_mime_type="application/json"))
    data = json.loads(resp.text)
    if not isinstance(data, dict) or not isinstance(data.get("reference_spec"), dict) \
            or not isinstance(data.get("assembled_prompt"), str):
        raise ValueError("Planner must return {reference_spec: object, assembled_prompt: string}")
    return data["reference_spec"], data["assembled_prompt"]
