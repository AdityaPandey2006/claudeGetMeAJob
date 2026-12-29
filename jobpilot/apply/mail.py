"""Cover notes and email drafts. The app never sends email: the user opens the draft and sends it."""
import mimetypes
import re
from email.message import EmailMessage

from .. import db
from ..paths import data_dir
from ..resume import STRINGS, fill_prompt, obj, quoted, resume_path

NOTE_SCHEMA = obj({"subject": {"type": "string"}, "note": {"type": "string"}, "evidence": STRINGS})


def write_note(job, engine):
    """A short cover note using only facts from the resume."""
    cached = db.get(f"note:{job['key']}")
    if cached:
        return cached
    profile, resume = db.get("profile"), db.get("resume")
    if not engine:
        return {"subject": f"Application: {job['title']}" + (f", {profile['name']}" if profile.get("name") else ""),
                "note": "", "warning": "Cover notes need Claude Code or Codex. Write your own message here."}
    reply = engine.ask(fill_prompt("note", {
        "person": profile, "resume": resume["text"], "saved_answers": db.answers(),
        "job": {"title": job["title"], "company": job["company"], "text": job["description"][:6000]}}), NOTE_SCHEMA)
    note = {"subject": reply["subject"], "note": reply["note"], "warning": ""}
    if not quoted(reply["evidence"], resume["text"]):
        note["warning"] = "We couldn't match this note to your resume. Check every fact before using it."
    db.put(f"note:{job['key']}", note)
    return note


def save_note(job, subject, text):
    db.put(f"note:{job['key']}", {"subject": subject, "note": text, "warning": ""})


def make_draft(job, to, note):
    """An .eml file that opens in the user's own email app, with the resume attached."""
    profile = db.get("profile")
    m = EmailMessage()
    m["To"] = to
    m["Subject"] = re.sub(r"[\r\n]+", " ", note["subject"])
    if profile.get("email"):
        m["From"] = profile["email"]
    m["X-Unsent"] = "1"  # tells Outlook to open it ready to send
    m.set_content(note["note"] or "")
    resume = resume_path()
    if resume:
        kind, sub = (mimetypes.guess_type(resume.name)[0] or "application/octet-stream").split("/")
        m.add_attachment(resume.read_bytes(), maintype=kind, subtype=sub, filename=resume.name)
    folder = data_dir() / "drafts"
    folder.mkdir(exist_ok=True)
    name = re.sub(r"[^\w-]+", "-", f"{job['company']}-{job['title']}").strip("-")[:70]
    path = folder / f"{name}-{job['key'][:6]}.eml"
    path.write_bytes(bytes(m))
    db.note_application(job, db.DRAFTED, f"Email draft to {to}")
    return path
