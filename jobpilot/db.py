"""One SQLite file for the profile, answers, jobs, cached scores and applications."""
import json
import re
import shutil
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime

from .paths import data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (key TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scores (cache_key TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS answers (norm TEXT PRIMARY KEY, question TEXT NOT NULL, answer TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS applications (
  job_key TEXT PRIMARY KEY, title TEXT, company TEXT, url TEXT,
  status TEXT NOT NULL, detail TEXT, automatic INTEGER DEFAULT 0, at TEXT NOT NULL);
"""

# What an application can be. A job in BLOCKING can't be applied to again.
SENDING, SUBMITTED, SENT, NOT_CONFIRMED = "Sending", "Submitted", "Sent", "Not confirmed"
FAILED, DRAFTED, NEEDS_YOU = "Not submitted", "Draft ready", "Needs you"
BLOCKING = (SENDING, SUBMITTED, SENT, NOT_CONFIRMED)

_lock = threading.RLock()


class AlreadyApplied(Exception):
    pass


class DailyLimit(Exception):
    pass


@contextmanager
def connect():
    with _lock:
        con = sqlite3.connect(data_dir() / "jobpilot.db", timeout=20)
        con.row_factory = sqlite3.Row
        try:
            con.executescript(SCHEMA)
            with con:
                yield con
        finally:
            con.close()


def get(key, default=None):
    with connect() as c:
        row = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def put(key, value):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (key, json.dumps(value)))


def save_jobs(jobs):
    with connect() as c:
        c.executemany("INSERT OR REPLACE INTO jobs VALUES (?,?)", [(j["key"], json.dumps(j)) for j in jobs])


def job(key):
    with connect() as c:
        row = c.execute("SELECT data FROM jobs WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def cached_score(cache_key):
    with connect() as c:
        row = c.execute("SELECT data FROM scores WHERE cache_key=?", (cache_key,)).fetchone()
    return json.loads(row[0]) if row else None


def cache_score(cache_key, data):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO scores VALUES (?,?)", (cache_key, json.dumps(data)))


# --- saved answers ---------------------------------------------------------

def normalise(question):
    return re.sub(r"[^\w]+", " ", (question or "").lower()).strip()


def save_answer(question, answer):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO answers VALUES (?,?,?)", (normalise(question), question, answer))


def delete_answer(question):
    with connect() as c:
        c.execute("DELETE FROM answers WHERE norm=?", (normalise(question),))


def answers():
    with connect() as c:
        return {r["question"]: r["answer"] for r in c.execute("SELECT * FROM answers ORDER BY question")}


def answer_for(question):
    with connect() as c:
        row = c.execute("SELECT answer FROM answers WHERE norm=?", (normalise(question),)).fetchone()
    return row[0] if row else None


# --- applications ----------------------------------------------------------

def application(job_key):
    with connect() as c:
        row = c.execute("SELECT * FROM applications WHERE job_key=?", (job_key,)).fetchone()
    return dict(row) if row else None


def applications():
    with connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM applications ORDER BY at DESC")]


def begin_application(job, automatic=False, daily_limit=10):
    """Record the attempt BEFORE anything is sent. Raises if the job was already applied to."""
    with connect() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT status FROM applications WHERE job_key=?", (job["key"],)).fetchone()
        if row and row[0] in BLOCKING:
            raise AlreadyApplied(f"Already recorded for this job: {row[0]}")
        if automatic:
            used = c.execute("SELECT count(*) FROM applications WHERE automatic=1 AND status IN (?,?,?,?) "
                             "AND at LIKE ?", (*BLOCKING, f"{date.today()}%")).fetchone()[0]
            if used >= daily_limit:
                raise DailyLimit(f"Today's limit of {daily_limit} automatic applications is reached.")
        _write(c, job, SENDING, "", automatic)


def set_application(job, status, detail=""):
    with connect() as c:
        row = c.execute("SELECT automatic FROM applications WHERE job_key=?", (job["key"],)).fetchone()
        _write(c, job, status, detail, bool(row and row[0]))


def note_application(job, status, detail=""):
    """Record a softer status (draft ready, needs you) without hiding a real application."""
    with connect() as c:
        row = c.execute("SELECT status FROM applications WHERE job_key=?", (job["key"],)).fetchone()
        if not (row and row[0] in BLOCKING):
            _write(c, job, status, detail, False)


def clear_application(job_key):
    with connect() as c:
        c.execute("DELETE FROM applications WHERE job_key=?", (job_key,))


def recover_interrupted():
    """If the app died mid-send we can't know whether it arrived, so never retry it silently."""
    with connect() as c:
        c.execute("UPDATE applications SET status=?, detail=? WHERE status=?",
                  (NOT_CONFIRMED, "The app stopped while sending. Check your email before trying again.", SENDING))


def _write(c, job, status, detail, automatic):
    c.execute("INSERT OR REPLACE INTO applications VALUES (?,?,?,?,?,?,?,?)",
              (job["key"], job.get("title"), job.get("company"), job.get("url"), status, detail,
               int(automatic), datetime.now().isoformat(timespec="seconds")))


def wipe():
    """Delete everything in data/, including the browser's saved sign-ins."""
    with _lock:
        d = data_dir()
        for item in d.iterdir():
            shutil.rmtree(item) if item.is_dir() and not item.is_symlink() else item.unlink()
