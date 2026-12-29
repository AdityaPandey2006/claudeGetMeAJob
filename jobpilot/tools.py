"""Download and remove the 15 upstream repos, always from their own source at the listed commit."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

from .paths import REPOS, tools_dir

SKILLS_HOME = Path.home() / ".claude" / "skills"
HEAVY = "optional-heavy"


class ToolError(Exception):
    pass


def repos():
    return json.loads(REPOS.read_text(encoding="utf-8"))


def find_repo(name):
    match = next((r for r in repos() if r["name"].lower() == name.lower()), None)
    if not match:
        raise ToolError(f"There's no tool called {name}.")
    return match


def manifest():
    f = tools_dir() / "installed.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _save_manifest(data):
    tools_dir().mkdir(parents=True, exist_ok=True)
    (tools_dir() / "installed.json").write_text(json.dumps(data, indent=1), encoding="utf-8")


def listing():
    done = manifest()
    return [{**r, "installed": r["name"] in done, "skills": len(done.get(r["name"], {}).get("skills", {})),
             "heavy": r["tier"] in (HEAVY, "core-api")} for r in repos()]


def free_mb():
    folder = tools_dir()
    while not folder.exists():
        folder = folder.parent
    return shutil.disk_usage(folder).free // 2**20


def commands(repo):
    """Exactly what an install runs, so it can be shown first."""
    folder = str(tools_dir() / repo["name"])
    return [["git", "init", "-q", folder],
            ["git", "-C", folder, "fetch", "-q", "--depth", "1", repo["url"], repo["commit"]],
            ["git", "-C", folder, "checkout", "-q", "--detach", "FETCH_HEAD"]]


def install(name, say=print):
    """Download the source only. Nothing inside the repo is run."""
    repo = find_repo(name)
    done = manifest()
    if repo["name"] in done:
        raise ToolError(f"{repo['name']} is already installed.")
    folder = tools_dir() / repo["name"]
    if folder.exists():
        raise ToolError(f"{folder} already exists and wasn't added by this app. Move it first.")
    if free_mb() < repo["size_installed_mb"] + 500:
        raise ToolError(f"Not enough free disk space for {repo['name']}.")
    say(f"Downloading {repo['name']}")
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
    try:
        for c in commands(repo):
            subprocess.run(c, check=True, capture_output=True, text=True, env=env, timeout=900)
        head = subprocess.run(["git", "-C", str(folder), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        if head.strip() != repo["commit"]:
            raise ToolError("The download didn't match the listed version, so it was removed.")
    except (subprocess.SubprocessError, OSError, ToolError) as e:
        if folder.exists():
            _delete(folder)
        if isinstance(e, ToolError):
            raise
        raise ToolError(f"{repo['name']} couldn't be downloaded. {(getattr(e, 'stderr', '') or str(e)).strip()[-200:]}") from e
    done[repo["name"]] = {"commit": repo["commit"], "skills": {}}
    _save_manifest(done)
    return folder


def pack_skills(name):
    """The skill folders in a downloaded repo: {skill name: folder}."""
    folder = tools_dir() / find_repo(name)["name"]
    if (folder / "SKILL.md").exists():
        return {folder.name: folder}
    found = sorted((folder / "skills").glob("*/SKILL.md")) or sorted((folder / ".claude/skills").glob("*/SKILL.md"))
    return {f.parent.name: f.parent for f in found}


def add_skills(name):
    """Copy a pack into ~/.claude/skills. Existing skills are never touched. Returns (added, skipped)."""
    repo, done = find_repo(name), manifest()
    if repo["name"] not in done:
        raise ToolError(f"Download {repo['name']} first.")
    added, skipped = [], []
    for skill, source in pack_skills(name).items():
        target = SKILLS_HOME / skill
        if target.exists() or target.is_symlink():
            skipped.append(skill)
            continue
        # Links could point anywhere on the computer, so they are left out.
        shutil.copytree(source, target, ignore=lambda d, names: [
            n for n in names if n == ".git" or (Path(d) / n).is_symlink()])
        done[repo["name"]]["skills"][skill] = {str(f.relative_to(target)): _hash(f)
                                               for f in target.rglob("*") if f.is_file()}
        _save_manifest(done)  # after each one, so an interruption is still undoable
        added.append(skill)
    return added, skipped


def _hash(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def remove(name):
    """Undo exactly what was added. Files the user changed or created are kept. Returns the kept ones."""
    repo, done = find_repo(name), manifest()
    if repo["name"] not in done:
        raise ToolError(f"{repo['name']} isn't installed.")
    kept = []
    for skill, files in done[repo["name"]]["skills"].items():
        target = SKILLS_HOME / skill
        for rel, digest in files.items():
            f = target / rel
            if f.is_file():
                f.unlink() if _hash(f) == digest else kept.append(str(f))
        folders = sorted((d for d in target.rglob("*") if d.is_dir()), reverse=True) if target.exists() else []
        for d in [*folders, target]:
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
    folder = tools_dir() / repo["name"]
    if folder.exists():
        _delete(folder)
    del done[repo["name"]]
    _save_manifest(done)
    return kept


def _delete(folder):
    def writable(action, path, _):  # git marks its files read-only on Windows
        os.chmod(path, stat.S_IWRITE)
        action(path)
    shutil.rmtree(folder, onerror=writable)
