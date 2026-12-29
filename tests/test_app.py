import io
import json
import re
import subprocess
import time

import pytest
from docx import Document
from fastapi.testclient import TestClient

from jobpilot import cli, db, engines, resume, tools
from jobpilot.app import create_app
from jobpilot.engines import EngineError, UsageLimit
from jobpilot.engines.claude import Claude
from jobpilot.engines.codex import Codex

from .conftest import RESUME, FakeAI, job
from .test_apply import WHY

HOME = {"origin": "http://127.0.0.1:9", "host": "127.0.0.1:9"}


@pytest.fixture
def site(browser):
    with TestClient(create_app("secret", 9, browser), base_url="http://127.0.0.1:9", headers=HOME) as c:
        c.get("/open?token=secret")
        yield c


def docx(text):
    d, out = Document(), io.BytesIO()
    for line in text.splitlines():
        d.add_paragraph(line)
    d.save(out)
    return out.getvalue()


def test_other_websites_cannot_use_the_app(browser):
    with TestClient(create_app("secret", 9, browser), base_url="http://127.0.0.1:9", headers=HOME) as c:
        assert c.get("/").status_code == 403
        assert c.get("/open?token=wrong").status_code == 403
        c.get("/open?token=secret")
        assert c.get("/").status_code == 200
        assert c.get("/", headers={"host": "evil.example"}).status_code == 403
        assert c.post("/wipe", headers={"origin": "https://evil.example"}).status_code == 403
        assert c.post("/wipe", headers={"origin": ""}).status_code == 403


def test_whole_journey_without_ai(site, monkeypatch):
    from jobpilot import pipeline

    from .conftest import FakeSource
    bad = job(title="Software <script>alert(1)</script> Intern", company="Evil", url="javascript:alert(1)")
    monkeypatch.setattr(pipeline, "all_sources", lambda li: [FakeSource([job(), bad])])
    r = site.post("/resume", files={"resume": ("me.docx", docx(RESUME))})
    assert "Check your details" in r.text and "priya@example.com" in r.text
    site.post("/details", data={"name": "Priya Example", "email": "priya@example.com", "skills": "Python, React",
                                "is_student": "yes", "graduation_year": "2029"})
    r = site.post("/want", data={"kinds": "internship", "roles": "software", "mode": "remote", "count": "5"})
    assert "Finding jobs" in r.text
    for _ in range(50):
        if not site.get("/api/progress").json()["running"]:
            break
        time.sleep(.1)
    page = site.get("/results").text
    assert "Basic matching" in page and "2 matches" in page
    assert "<script>alert" not in page and 'href="javascript' not in page
    csv = site.get("/results.csv").text
    assert len(csv.splitlines()) == 3 and "javascript:" not in csv
    for path in ("/", "/details", "/want", "/progress", "/applications", "/answers", "/tools", "/settings",
                 f"/apply/{job()['key']}"):
        assert site.get(path).status_code == 200, path


def test_bad_choices_keep_what_was_typed(site, person):
    r = site.post("/want", data={"kinds": "internship", "roles": "plumber", "min_pay": "500"})
    assert "Add the currency" in r.text and "plumber" in r.text


def test_nothing_is_sent_until_the_send_button(site, person, employer, monkeypatch):
    monkeypatch.setattr(engines, "choose", lambda: FakeAI(answers=WHY))
    j = job(apply_link=employer.at("/questions"))
    db.save_jobs([j])
    page = site.post(f"/apply/{j['key']}/open").text
    assert "Fill in and send" in page
    label = {re.split(r' \*| \(required', m[2])[0]: m[1] for m in re.finditer(r'<label for="(f\w+)">([^<]+)</label>', page)}
    data = {label["Full name"]: "Priya Example", label["Email"]: "priya@example.com",
            label["Why do you want this internship?"]: "My own words", label["Graduation year"]: "2029",
            label["Do you need a visa?"]: "No", label["I agree to the terms"]: "Yes"}
    assert "Filled in and checked" in site.post(f"/apply/{j['key']}/form", data=data).text
    assert employer.sent == []
    assert "Submitted" in site.post(f"/apply/{j['key']}/form", data={**data, "send": "1"}).text
    assert len(employer.sent) == 1 and employer.sent[0]["why"] == "My own words"
    assert db.answer_for("Graduation year *") == "2029"
    site.post(f"/apply/{j['key']}/form", data={**data, "send": "1"})
    assert len(employer.sent) == 1


def test_automatic_sending_is_off_by_default(site, person):
    assert "Turn on automatic sending" in site.post("/auto").text


def test_delete_everything(site, person, tmp_path):
    site.post("/wipe")
    assert db.get("resume") is None and not (tmp_path / "data" / "resume").exists()


def test_cli_sends_only_what_was_reviewed(person, employer, capsys, monkeypatch):
    monkeypatch.setattr("jobpilot.apply.in_cloud", lambda: True)  # no window, as in the cloud
    j = job(apply_link=employer.at("/plain"))
    db.save_jobs([j])
    cli.main(["apply", j["key"]])
    code = re.search(r"--send (\w+)", capsys.readouterr().out)[1]
    assert employer.sent == []
    with pytest.raises(SystemExit):
        cli.main(["apply", j["key"], "--send", "wrong"])
    assert employer.sent == []
    cli.main(["apply", j["key"], "--send", code])
    assert "Submitted." in capsys.readouterr().out and len(employer.sent) == 1


@pytest.mark.parametrize("name,content,part", [
    ("a.txt", b"hello", "PDF or Word"), ("a.pdf", b"%PDF-1.4 broken", "couldn't be opened"),
    ("a.pdf", b"%PDF-" + b"0" * (6 * 1024 * 1024), "5 MB"), ("a.docx", b"PK\x03\x04zzz", "couldn't be opened"),
])
def test_bad_resumes_are_explained(name, content, part):
    with pytest.raises(resume.ResumeError, match=part):
        resume.read_text(name, content)


def test_picture_only_resume():
    with pytest.raises(resume.ResumeError, match="no readable text"):
        resume.read_text("scan.docx", docx(""))


def test_basic_profile():
    p = resume.basic_profile(RESUME)
    assert (p["name"], p["email"]) == ("Priya Example", "priya@example.com") and "react" in p["skills"]


# --- AI engines, with the real commands replaced ---

SCHEMA = {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}


def fake_command(monkeypatch, module, stdout="", stderr="", code=0, out_file=None):
    calls = []

    def run(args, prompt, cwd, timeout=300):
        calls.append((args, prompt, cwd))
        if out_file is not None:
            open(args[args.index("--output-last-message") + 1], "w").write(out_file)
        return subprocess.CompletedProcess(args, code, stdout, stderr)
    monkeypatch.setattr(f"jobpilot.engines.{module}.run_command", run)
    monkeypatch.setattr(f"jobpilot.engines.{module}.shutil.which", lambda n: f"/bin/{n}")
    return calls


def test_claude_command(monkeypatch):
    calls = fake_command(monkeypatch, "claude", json.dumps({"is_error": False, "structured_output": {"n": 7}}))
    assert Claude().ask("secret text", SCHEMA) == {"n": 7}
    args, prompt, _ = calls[0]
    assert args[args.index("--tools") + 1] == "" and "secret text" not in " ".join(args) and prompt == "secret text"


def test_codex_command(monkeypatch):
    calls = fake_command(monkeypatch, "codex", out_file='{"n": 7}')
    assert Codex().ask("secret text", SCHEMA) == {"n": 7}
    assert "read-only" in calls[0][0] and "secret text" not in " ".join(calls[0][0])


def test_ai_problems(monkeypatch):
    fake_command(monkeypatch, "claude", json.dumps({"is_error": True, "result": "You've hit your session limit"}))
    with pytest.raises(UsageLimit):
        Claude().ask("x", SCHEMA)
    calls = fake_command(monkeypatch, "claude", json.dumps({"is_error": False, "structured_output": {"n": "bad"}}))
    with pytest.raises(EngineError, match="wrong format"):
        Claude().ask("x", SCHEMA)
    assert len(calls) == 2  # tried once more


# --- tools ---

@pytest.fixture
def pack(tmp_path, monkeypatch):
    """A tiny local git repo standing in for an upstream skill pack."""
    src = tmp_path / "upstream"
    for name in ("one", "two"):
        (src / "skills" / name).mkdir(parents=True)
        (src / "skills" / name / "SKILL.md").write_text(name)
    git = ["git", "-C", str(src), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for c in (["init", "-q"], ["add", "."], ["commit", "-qm", "x"]):
        subprocess.run([*git, *c], check=True)
    sha = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    repo = {"name": "pack", "url": src.as_uri(), "commit": sha, "tier": "skills", "size_installed_mb": 1,
            "licence": "MIT", "purpose": "x"}
    monkeypatch.setattr(tools, "repos", lambda: [repo])
    monkeypatch.setattr(tools, "SKILLS_HOME", tmp_path / "skills")
    return repo


def test_tools_install_and_remove_exactly(pack, tmp_path):
    mine = tmp_path / "skills" / "one"
    mine.mkdir(parents=True)
    (mine / "SKILL.md").write_text("my own")
    tools.install("pack", lambda t: None)
    assert tools.add_skills("pack") == (["two"], ["one"])
    assert tools.remove("pack") == []
    assert (mine / "SKILL.md").read_text() == "my own"
    assert not (tmp_path / "skills" / "two").exists() and not (tools.tools_dir() / "pack").exists()


def test_remove_keeps_files_the_user_changed(pack, tmp_path):
    tools.install("pack", lambda t: None)
    tools.add_skills("pack")
    (tmp_path / "skills" / "two" / "SKILL.md").write_text("edited")
    assert len(tools.remove("pack")) == 1 and (tmp_path / "skills" / "two" / "SKILL.md").read_text() == "edited"


def test_wrong_commit_is_refused(pack):
    pack["commit"] = "0" * 40
    with pytest.raises(tools.ToolError):
        tools.install("pack", lambda t: None)
    assert not (tools.tools_dir() / "pack").exists() and tools.manifest() == {}
