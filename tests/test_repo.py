"""Checks on the repository itself, mostly that nothing personal can be published."""
import json
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from scripts import check_private

ROOT = Path(__file__).parent.parent


def ignored(path):
    return subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "--no-index", path]).returncode == 0


@pytest.mark.parametrize("path", [
    "data/jobpilot.db", "data/resume/me.pdf", "data/browser/Default/Cookies", "tools/x/README.md", "me.pdf", "cv.docx",
    "exports/jobpilot-results-2027-01-01.zip", "saved.json", "results.csv", "draft.eml", "1-HANDOFF-PRIVATE.md",
    "job-app-handoff.zip", ".env"])
def test_personal_files_are_ignored(path):
    assert ignored(path)


def test_code_is_not_ignored():
    for path in ("README.md", "jobpilot/app.py", "jobpilot/tools.py", ".claude/skills/find-jobs/SKILL.md", "uv.lock"):
        assert not ignored(path)


def test_no_personal_data_in_published_files():
    assert check_private.scan(check_private.published_files()) == []


@pytest.mark.parametrize("name,text", [
    ("a.md", "write to someone.real" + "@gmail.com"), ("a.md", "call +91 " + "98301 23456"),
    ("a.py", "key = 'sk-" + "ant-api03-abcdefghijklmnop'"), ("data/x.txt", "hello"), ("me.pdf", "")])
def test_the_check_catches_problems(name, text):
    assert check_private.problems(name, text)


def test_jobspy_version_matches_repos_json():
    pinned = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["uv"]["sources"]["python-jobspy"]["rev"]
    repos = json.loads((ROOT / "repos.json").read_text())
    assert pinned == next(r["commit"] for r in repos if r["name"] == "JobSpy")
    assert len(repos) == 15 and all(re.fullmatch(r"[0-9a-f]{40}", r["commit"]) for r in repos)


def test_all_repos_are_credited():
    credits = (ROOT / "CREDITS.md").read_text()
    assert all(r["url"] in credits for r in json.loads((ROOT / "repos.json").read_text()))
