"""Shared helpers for the turnaround-studio harness."""
import json
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv
from google import genai
from google.genai import types

ROOT = Path(__file__).resolve().parent.parent
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}

load_dotenv(ROOT / ".env")


def model(name: str) -> str:
    """Model id from env (PLANNER_MODEL / IMAGE_MODEL / CRITIC_MODEL), defaults match .env.example."""
    defaults = {"PLANNER_MODEL": "gemini-4-neon", "IMAGE_MODEL": "gemini-3-pro-image",
                "CRITIC_MODEL": "gemini-3.5-flash-lite"}
    return os.getenv(name) or defaults[name]


def get_client() -> genai.Client:
    if not os.getenv("GEMINI_API_KEY"):
        raise SystemExit("GEMINI_API_KEY is not set (copy .env.example to .env and fill it in).")
    version = os.getenv("GOOGLE_GENAI_API_VERSION")
    opts = types.HttpOptions(api_version=version, retry_options=types.HttpRetryOptions(attempts=4, initial_delay=2.0))
    return genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=opts)


def load_ref_images(refs_dir: Path) -> list[tuple[str, types.Part]]:
    refs_dir = Path(refs_dir)
    if not refs_dir.is_dir():
        raise FileNotFoundError(f"refs folder not found: {refs_dir}")
    files = sorted(p for p in refs_dir.iterdir() if p.suffix.lower() in MIME)
    return [(p.name, types.Part.from_bytes(data=p.read_bytes(), mime_type=MIME[p.suffix.lower()]))
            for p in files]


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
