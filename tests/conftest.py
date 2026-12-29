"""Everything here is made up. No test contacts a real employer, job site or AI."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from jobpilot import db
from jobpilot.sources import make_job

RESUME = """Priya Example
priya@example.com | +91 98765 43210 | github.com/priya-example
B.Sc. Computer Science, 2025 to 2029
Skills: Python, React, Node.js, MongoDB, Docker
Built a recipe site with React and Express used by 200 people."""

PROFILE = {"name": "Priya Example", "email": "priya@example.com", "phone": "+91 98765 43210", "location": "Pune",
           "linkedin": None, "github": "https://github.com/priya-example", "website": None,
           "education": "B.Sc. Computer Science", "skills": ["Python", "React", "Node.js", "MongoDB", "Docker"],
           "suggested_roles": ["software engineer"], "is_student": True, "graduation_year": 2029,
           "graduation_is_guess": False}

GOOD = {"fit": 80, "evidence": ["Python, React"], "gaps": [], "eligible": "yes", "eligibility_note": "",
        "actual_kind": "internship", "actual_work_mode": "remote", "duration_months": 3, "start_date": None,
        "pay": "Not listed", "asks_for_money": False, "warnings": [], "reason": "You know React."}


@pytest.fixture(autouse=True)
def private_data(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBPILOT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("JOBPILOT_TOOLS", str(tmp_path / "tools"))
    monkeypatch.setenv("JOBPILOT_NO_AI", "1")
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)


@pytest.fixture
def person(tmp_path):
    folder = tmp_path / "data" / "resume"
    folder.mkdir(parents=True)
    (folder / "priya.pdf").write_bytes(b"%PDF-1.4 made up")
    db.put("resume", {"file": "priya.pdf", "text": RESUME})
    db.put("profile", PROFILE)
    db.put("profile_confirmed", True)
    return PROFILE


def job(title="Software Intern", company="Acme", text="Build things with Python and React. " * 10, **f):
    url = f.pop("url", f"https://jobs.example.com/{company}/{title}".replace(" ", "-"))
    base = {"source": "fake", "board": "fake", "kind": "internship", "work_mode": "remote"}
    return make_job(title=title, company=company, url=url, description=text, **{**base, **f})


class FakeAI:
    """Replies with whatever `score` says for each posting. Remembers every prompt."""
    name, label = "fake", "Fake AI"

    def __init__(self, score=None, error=None, answers=None):
        self.score, self.error, self.answers, self.prompts = score or (lambda p: {}), error, answers or {}, []

    def ask(self, prompt, schema):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        data = json.loads(prompt[prompt.index("\n{\n") + 1:])
        if "postings" in data:
            return {"results": [{"id": p["id"], **GOOD, **self.score(p)} for p in data["postings"]]}
        if "questions" in data:
            return {"answers": [{"id": q["id"], "answer": None, "evidence": [], **self.answers.get(q["question"], {})}
                                for q in data["questions"]]}
        return {"subject": "Application", "note": "Hello, I know React. Priya Example", "evidence": ["Python, React"]}


class FakeSource:
    name = label = "fake"
    hosts = ["fake.example.com"]

    def __init__(self, *pages, error=None):
        self._pages, self.error = pages, error

    def pages(self, want, role, kind):
        if self.error:
            raise self.error
        yield from self._pages


DROPDOWN = """<label for=c>Country *</label><div class=select><span id=picked></span>
<input id=c role=combobox aria-required=true onclick="box.hidden = false" onkeydown="if (event.key === 'Escape') box.hidden = true">
<div id=box hidden><div role=option onclick="pick(this)">India</div><div role=option onclick="pick(this)">Indiana</div></div></div>
<input type=hidden name=country id=chosen><script>function pick(o) { picked.textContent = chosen.value = o.textContent;
c.value = ''; box.hidden = true; }</script>"""
FIELDS = """
<label for=n>Full name *</label><input id=n name=name required>
<label for=e>Email *</label><input id=e name=email type=email required>
<label for=r>Resume/CV *</label><input id=r type=file name=resume required style="{file_style}">
{extra}
<input name=website_trap style="display:none">
"""
PAGE = """<!doctype html><title>Apply</title><h1>Apply to Acme</h1><form id=f onsubmit="return go()">{fields}
<button type=submit>Submit application</button></form><script>
async function post() {{ const d = {{}}; for (const [k, v] of new FormData(f)) d[k] = v.name ?? v;
  await fetch('/sent', {{method: 'POST', body: JSON.stringify(d)}}); }}
function go() {{ {script}; return false; }}</script>"""
OK = "post().then(() => document.body.innerHTML = '<h1>Thank you for applying!</h1>')"
EXTRA = {
    "plain": "", "dropdown": DROPDOWN,
    "questions": """<label for=w>Why do you want this internship? *</label><textarea id=w name=why required></textarea>
      <label for=g>Graduation year *</label><select id=g name=grad required><option value="">Choose</option>
      <option>2027</option><option>2029</option></select>
      <fieldset><legend>Do you need a visa? *</legend><label><input type=radio name=visa value=y>Yes</label>
      <label><input type=radio name=visa value=n>No</label></fieldset>
      <label><input type=checkbox name=terms required> I agree to the terms</label>""",
}


def form_page(path):
    fields = FIELDS.format(extra=EXTRA.get(path[1:], ""),
                           file_style="display:none" if path == "/questions" else "")
    if path == "/framed":
        return "<h1>Careers</h1><div id=x></div><script>setTimeout(() => x.innerHTML = '<iframe src=/plain width=800 height=600></iframe>', 900)</script>"
    if path == "/login":
        return "<h1>Sign in</h1><input type=email><input type=password>"
    if path == "/captcha":
        fields += "<div class=g-recaptcha data-sitekey=x>I'm not a robot</div>"
    script = {
        "/error": "post().then(() => { const p = document.createElement('p'); p.setAttribute('role', 'alert'); "
                  "p.textContent = 'Something went wrong. Please try again.'; f.append(p); })",
        "/silent": "post()",
        # Shows an error AND words that sound like success.
        "/mixed": "post().then(() => { const p = document.createElement('p'); p.className = 'error'; p.textContent = "
                  "'Phone is invalid.'; f.append(p); f.append('Thank you for applying soon'); })",
    }.get(path, OK)
    return PAGE.format(fields=fields, script=script)


@pytest.fixture
def employer(monkeypatch):
    """A fake employer website. `employer.sent` holds every application it received."""
    monkeypatch.setenv("JOBPILOT_ALLOW_LOCAL", "1")
    sent = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(form_page(self.path).encode())

        def do_POST(self):
            sent.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.sent, server.at = sent, lambda path: f"http://127.0.0.1:{server.server_port}{path}"
    yield server
    server.shutdown()


@pytest.fixture
def browser():
    from jobpilot.apply import Browser
    b = Browser(headless=True)
    yield b
    b.close()
