"""Where things live. Everything personal stays under data/, which git ignores."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "prompts"
REPOS = ROOT / "repos.json"


def data_dir() -> Path:
    d = Path(os.environ.get("JOBPILOT_DATA") or ROOT / "data")
    d.mkdir(parents=True, exist_ok=True)
    return d


def tools_dir() -> Path:
    return Path(os.environ.get("JOBPILOT_TOOLS") or ROOT / "tools")


def in_cloud() -> bool:
    return os.environ.get("CLAUDE_CODE_REMOTE") == "true"
