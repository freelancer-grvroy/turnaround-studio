"""Copy the canonical SKILL.md (.claude) over the other two copies. Run after editing it."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / ".claude/skills/turnaround/SKILL.md"
for dst in (ROOT / ".agents/skills/turnaround/SKILL.md", ROOT / ".gemini/antigravity/skills/turnaround/SKILL.md"):
    dst.write_text(SRC.read_text(encoding="utf-8"), encoding="utf-8")
    print("synced", dst.relative_to(ROOT))
