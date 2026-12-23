"""Build dist/turnaround-studio-<version>.zip for Agensi (or any SKILL.md marketplace).

The zip root is the skill folder: SKILL.md (marketplace header + the canonical workflow), scripts, prompts,
requirements, .env.example (no secrets), README, LICENSE, example config. Never jobs/, .env, .venv or caches.
Aborts if anything in the zip looks like a secret.  Run: python scripts/package_skill.py
"""
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = (ROOT / "VERSION").read_text().strip()
CANON = ROOT / ".claude/skills/turnaround/SKILL.md"
FILES = ["README.md", "ARCHITECTURE.md", "LICENSE", "CHANGELOG.md", "VERSION", "requirements.txt", ".env.example",
         "examples/pistol_studio/job_config.json"]
TREES = ["scripts", "prompts"]
SKIP = {"__pycache__", ".pytest_cache"}
REPO_ONLY = {"scripts/test_harness_offline.py", "scripts/package_skill.py", "scripts/sync_skill.py"}  # need the repo layout
SECRET = re.compile(r"AIza[0-9A-Za-z_\-]{30,}|sk-or-v1-[0-9a-f]{20,}|sk-[A-Za-z0-9]{32,}|(?:API_KEY|TOKEN|SECRET)\s*=\s*(?!your_)[A-Za-z0-9_\-]{16,}")


def skill_md() -> str:
    body = CANON.read_text(encoding="utf-8").split("---", 2)[2].lstrip("\n")
    body = body.replace("# Turnaround Studio Interactive Skill\n\n", "", 1)
    return (ROOT / "packaging/agensi_header.md").read_text(encoding="utf-8").replace("{VERSION}", VERSION) + body


def collect() -> dict[str, bytes]:
    out = {"SKILL.md": skill_md().encode()}
    paths = [ROOT / f for f in FILES]
    for t in TREES:
        paths += [p for p in (ROOT / t).rglob("*") if p.is_file() and not SKIP & set(p.parts) and p.suffix != ".pyc"]
    for p in paths:
        if p.relative_to(ROOT).as_posix() not in REPO_ONLY:
            out[p.relative_to(ROOT).as_posix()] = p.read_bytes()
    return out


def main() -> None:
    files = collect()
    bad = [n for n, b in files.items() if SECRET.search(b.decode("utf-8", "ignore"))]
    if bad:
        sys.exit(f"abort: possible secret in {bad}")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    out = dist / f"turnaround-studio-{VERSION}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in sorted(files.items()):
            z.writestr(f"turnaround-studio/{name}", data)
    print(f"{out.relative_to(ROOT)}: {len(files)} files, {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
