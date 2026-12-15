"""ACT stage: image generation and surgical edits."""
from pathlib import Path

from google.genai import types

from utils import generate, image_part, labeled_refs, model, save_image_from_response


def _generate(client, contents: list, aspect_ratio: str, out_path: Path) -> Path:
    resp = generate(client, "act", model=model("IMAGE_MODEL"), contents=contents,
                    config=types.GenerateContentConfig(
                        response_modalities=["IMAGE"],
                        image_config=types.ImageConfig(aspect_ratio=aspect_ratio)))
    return save_image_from_response(resp, out_path)


def generate_initial(client, prompt: str, ref_images: list[tuple[str, types.Part]],
                     aspect_ratio: str, out_path: Path) -> Path:
    return _generate(client, [*labeled_refs(ref_images), prompt], aspect_ratio, out_path)


def locked_delta_prompt(failed_deltas: list[str]) -> str:
    fixes = "\n".join(f"- {d}" for d in failed_deltas)
    return ("Keep the pose, lighting, framing, background, and all other gear identical. "
            f"Only fix these exact issues:\n{fixes}")


def generate_surgical_edit(client, prev_image_path: Path, ref_images: list[tuple[str, types.Part]],
                           failed_deltas: list[str], aspect_ratio: str, out_path: Path) -> Path:
    contents = ["Image to edit (previous attempt):", image_part(prev_image_path),
                *labeled_refs(ref_images), locked_delta_prompt(failed_deltas)]
    return _generate(client, contents, aspect_ratio, out_path)
