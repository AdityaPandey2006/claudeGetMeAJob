"""Stops personal data being committed. Runs before each commit, in the tests, and on GitHub.

    python scripts/check_private.py            every file git would publish
    python scripts/check_private.py --staged   what's about to be committed
    python scripts/check_private.py --history  every version of every file ever committed
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BAD_PATH = re.compile(r"(^|/)(data|tools|exports)/|\.(pdf|docx|eml|db|sqlite\w*|zip)$|handoff|saved\.json$|"
                      r"results[^/]*\.csv$|(^|/)\.env", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}", re.I)
SAFE_EMAIL = re.compile(r"@([\w.-]+\.)?example(\.\w+)?$|@users\.noreply\.github\.com$|^noreply@anthropic\.com$|"
                        r"^git@github\.com$|\.(js|css|png)$", re.I)
PHONE = re.compile(r"\+\d{1,3}[ -]?\d{4,5}[ -]?\d{5,6}\b")
SAFE_PHONES = {"919876543210"}  # the made-up person in the tests
KEYS = re.compile(r"sk-(ant|proj)-[\w-]{10,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|"
                  r"-----BEGIN [A-Z ]*PRIVATE KEY|AIza[\w-]{30,}")


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, check=True).stdout


def problems(name, text):
    out = []
    if BAD_PATH.search(name):
        out.append(f"{name}: this kind of file is private")
    if name.endswith("uv.lock"):
        return out
    out += [f"{name}: email address {e}" for e in set(EMAIL.findall(text)) if not SAFE_EMAIL.search(e)]
    out += [f"{name}: phone number {p}" for p in set(PHONE.findall(text)) if re.sub(r"\D", "", p) not in SAFE_PHONES]
    out += [f"{name}: looks like a secret key" for _ in KEYS.findall(text)[:1]]
    return out


def published_files():
    names = git("ls-files", "-co", "--exclude-standard", "-z").decode().split("\0")
    return [(n, (ROOT / n).read_text(encoding="utf-8", errors="ignore")) for n in names if n and (ROOT / n).is_file()]


def staged_files():
    names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").decode().split("\0")
    return [(n, git("show", f":{n}").decode(errors="ignore")) for n in names if n]


def history():
    for line in git("rev-list", "--all", "--objects").decode().splitlines():
        sha, _, name = line.partition(" ")
        if name and git("cat-file", "-t", sha).strip() == b"blob":
            yield name, git("cat-file", "blob", sha).decode(errors="ignore")
    log = git("log", "--all", "--format=%an <%ae>%n%cn <%ce>%n%B").decode()
    yield "commit messages and authors", log


def scan(files):
    return [p for name, text in files for p in problems(name, text)]


if __name__ == "__main__":
    pick = {"--staged": staged_files, "--history": history}.get(sys.argv[1] if len(sys.argv) > 1 else "", published_files)
    found = scan(pick())
    if found:
        print("Stopped: this would publish private information.\n  " + "\n  ".join(found))
        sys.exit(1)
    print("No personal data found.")
