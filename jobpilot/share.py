"""Save results to files, and load them back later so nobody applies twice."""
import csv
import io
import json
import zipfile
from datetime import date
from pathlib import Path

from . import db
from .apply.classify import safe_link
from .paths import ROOT, data_dir

COLUMNS = ["rank", "title", "company", "fit", "pay", "deadline", "location", "type", "dates", "reason", "warnings",
           "check first", "status", "link", "employer link", "id"]


def safe_cell(value):
    """Stop spreadsheet programs from running text that starts like a formula."""
    text = str(value if value is not None else "")
    return "'" + text if text[:1] in "=+-@\t\r" else text


def results_csv():
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(COLUMNS)
    status = {a["job_key"]: a["status"] for a in db.applications()}
    for i, j in enumerate((db.get("results") or {}).get("jobs", []), 1):
        w.writerow([safe_cell(v) for v in (
            i, j["title"], j["company"], j["fit"], j["pay"], j["deadline"] or "", j["location"], j["kind"] or "",
            j["dates"], j["reason"], " ".join(j["warnings"]), " ".join(j["checks"]), status.get(j["key"], ""),
            *(u if safe_link(u) else "" for u in (j["url"], j["apply_link"])), j["key"])])
    return out.getvalue()


def export(folder=None):
    folder = Path(folder or ROOT / "exports")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"jobpilot-results-{date.today()}.zip"
    saved = {"profile": db.get("profile"), "want": db.get("want"), "answers": db.answers(),
             "applications": db.applications()}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("results.csv", results_csv())
        z.writestr("saved.json", json.dumps(saved, indent=1))
        for draft in sorted((data_dir() / "drafts").glob("*.eml")):
            z.write(draft, f"drafts/{draft.name}")
    return path


def load(path):
    """Bring back applications, answers and choices. Returns how many applications were restored."""
    with zipfile.ZipFile(path) as z:
        if z.getinfo("saved.json").file_size > 10 * 1024 * 1024:
            raise ValueError("That file is too large.")
        saved = json.loads(z.read("saved.json"))
    known = {*db.BLOCKING, db.FAILED, db.DRAFTED, db.NEEDS_YOU}
    count = 0
    for a in saved.get("applications") or []:
        if a.get("status") not in known or not a.get("job_key"):
            continue
        now = db.application(a["job_key"])
        if now and now["status"] in db.BLOCKING:
            continue
        db.set_application({"key": a["job_key"], **{k: a.get(k) for k in ("title", "company", "url")}},
                           a["status"], a.get("detail") or "")
        count += 1
    for q, a in (saved.get("answers") or {}).items():
        if db.answer_for(q) is None:
            db.save_answer(q, a)
    for key in ("profile", "want"):
        if saved.get(key) and not db.get(key):
            db.put(key, saved[key])
    return count
