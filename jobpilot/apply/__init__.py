"""Applying: open the page, read the form, let the user review, fill in, submit, and prove it."""
import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from .. import db
from ..engines import EngineError
from ..paths import data_dir, in_cloud
from ..resume import resume_path
from ..sources import blocked_help
from . import forms
from .answers import resolve
from .classify import classify, hands_off, safe_link


class ApplyError(Exception):
    """A message that can be shown to the user as it is."""


def fingerprint(fields):
    """Ties an approval to these exact questions and answers."""
    parts = [[f["label"], f["kind"], f["answer"]] for f in fields]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:12]


def install_browser(say=print):
    say("Downloading the browser the app uses (about 180 MB, once only)")
    r = subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], capture_output=True, text=True)
    if r.returncode:
        raise ApplyError("The browser couldn't be downloaded. " + (
            blocked_help(["cdn.playwright.dev"], True) if in_cloud() else r.stderr.strip()[-300:]))


class Browser:
    """One visible Chromium window with its own saved profile. Nothing about it is disguised.

    Playwright must stay on one thread, so every call goes through a single worker.
    """

    def __init__(self, headless=None):
        self.headless = in_cloud() if headless is None else headless
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="browser")
        self.playwright = self.context = None
        self.denied = set()
        self.closed = False

    def do(self, action, *args):
        return self.worker.submit(action, *args).result()

    def _start(self):
        if self.context:
            try:
                self.context.pages  # noqa: B018
                self.context.cookies("https://example.com")
                return
            except Exception:  # the user closed the window
                self._stop()
        from playwright.sync_api import Error, sync_playwright
        self.playwright = sync_playwright().start()
        if not os.path.exists(self.playwright.chromium.executable_path):
            install_browser()
        try:
            self.context = self.playwright.chromium.launch_persistent_context(
                data_dir() / "browser", headless=self.headless, no_viewport=not self.headless)
        except Error as e:
            self._stop()
            raise ApplyError("The browser window couldn't open. " + str(e).splitlines()[0]) from e
        self.context.on("response", self._note_denied)

    def _note_denied(self, response):
        if response.status == 403 and "host_not_allowed" in response.headers.get("x-deny-reason", ""):
            self.denied.add(urlparse(response.url).hostname)

    def _stop(self):
        for thing, action in ((self.context, "close"), (self.playwright, "stop")):
            try:
                getattr(thing, action)() if thing else None
            except Exception:  # already gone
                pass
        self.context = self.playwright = None

    def page(self):
        """The tab the user is most likely looking at: the newest one."""
        pages = self.context.pages if self.context else []
        if not pages:
            raise ApplyError("The application page is closed. Open it again.")
        return pages[-1]

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.do(self._stop)
        self.worker.shutdown()

    # --- steps, all run on the worker thread ---

    def _open(self, url):
        from playwright.sync_api import Error
        if not safe_link(url):
            raise ApplyError("This link isn't a normal web page, so it wasn't opened.")
        self._start()
        self.denied.clear()
        for old in self.context.pages[1:]:
            old.close()
        page = self.context.pages[0] if self.context.pages else self.context.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
        except Error as e:
            host = urlparse(url).hostname
            if in_cloud():
                raise ApplyError(blocked_help([host], True)) from e
            raise ApplyError(f"{host} didn't open. {str(e).splitlines()[0]}") from e
        if self.denied:
            raise ApplyError(blocked_help(sorted(self.denied), in_cloud()))
        page.bring_to_front()

    def _read(self, job, engine, wait):
        page = self.page()
        if hands_off(page.url):
            return {"type": "manual", "fields": [], "why": "This site doesn't allow automatic applications. "
                                                           "Apply there yourself, using the answers below."}
        frame, fields = forms.find_form(page, wait)
        if self.denied:
            raise ApplyError(blocked_help(sorted(self.denied), in_cloud()))
        if not fields:
            if forms.needs_login(page):
                return {"type": "login", "fields": [], "why": "Sign in using the browser window, open the form, then "
                                                              "choose Read the form."}
            if forms.has_captcha(page):
                return {"type": "captcha", "fields": [], "why": "Complete the human check in the browser window, then "
                                                                "choose Read the form."}
            return {"type": "click", "fields": [], "why": "No form is showing yet. Click Apply in the browser window, "
                                                          "then choose Read the form."}
        captcha = forms.has_captcha(page)
        forms.read_choices(frame, fields)
        resume = db.get("resume")
        answered = resolve(fields, job, db.get("profile"), resume["text"], resume_path(), engine)
        can_submit = bool(forms.submit_button(frame))
        why = ("Fill it in here, then complete the human check and press Submit yourself." if captcha else
               "Check every answer. Nothing is sent until you approve." if can_submit else
               "This form has more than one step. Fill in this page, press Next in the browser, then read it again.")
        return {"type": "captcha" if captcha else "open", "fields": answered, "why": why, "url": page.url,
                "can_submit": can_submit and not captcha, "fingerprint": fingerprint(answered)}

    def _fill(self, fields):
        page = self.page()
        if hands_off(page.url):
            raise ApplyError("This site doesn't allow automatic applications.")
        frame = next((f for f in forms.frames(page)
                      if forms._try(lambda f=f: f.locator(f"[data-jp='{fields[0]['id']}']").count(), 0)), None)
        if not frame:
            raise ApplyError("The form has changed since it was read. Read it again.")
        return page, frame, forms.fill(frame, fields, {f["id"]: f["answer"] for f in fields})

    def _send(self, job, fields, automatic, limit):
        page, frame, problems = self._fill(fields)
        if problems:
            raise ApplyError("Nothing was sent. " + " ".join(problems[:4]))
        if forms.has_captcha(page):
            raise ApplyError("A human check appeared. Complete it in the browser window and press Submit yourself.")
        if not forms.submit_button(frame):
            raise ApplyError("Nothing was sent. There's no Submit button on this page yet.")
        db.begin_application(job, automatic, limit)  # recorded first, so a crash can't cause a second application
        try:
            outcome, detail = forms.press_submit(page, frame)
        except Exception as e:
            db.set_application(job, db.NOT_CONFIRMED, "Something went wrong while sending. Check your email before "
                                                      f"trying again. ({type(e).__name__})")
            return db.application(job["key"])
        if forms.has_captcha(page) and outcome == "unknown":
            outcome, detail = "error", "A human check appeared after pressing Submit. Complete it in the browser window."
        status = {"submitted": db.SUBMITTED, "error": db.FAILED, "unknown": db.NOT_CONFIRMED}[outcome]
        db.set_application(job, status, detail)
        return db.application(job["key"])

    # --- the public side ---

    def open(self, url):
        self.do(self._open, url)

    def read(self, job, engine, wait=12):
        return self.do(self._read, job, engine, wait)

    def fill(self, fields):
        return self.do(lambda: self._fill(fields)[2])

    def send(self, job, fields, automatic=False, limit=10):
        """Fill in, check and submit. The caller must already have the user's approval."""
        missing = [f["label"] for f in fields if f["required"] and f["answer"] in (None, "", [])]
        if missing:
            raise ApplyError("Nothing was sent. Still needs an answer: " + "; ".join(missing[:5]))
        return self.do(self._send, job, fields, automatic, limit)

    def proof(self):
        """After the user pressed Submit themselves: does the page confirm it?"""
        return self.do(lambda: forms.confirmation(self.page()))


def apply_automatically(browser, jobs, engine, say, stopped, limit):
    """Send what can honestly be sent. Everything else is left ready for the user."""
    from .mail import make_draft, write_note
    sent = 0
    for job in jobs:
        if stopped():
            say("Stopped. Nothing else will be sent.")
            break
        done = db.application(job["key"])
        if done and done["status"] in db.BLOCKING:
            continue
        plan = classify(job)
        name = f"{job['title']} at {job['company'] or 'an unnamed company'}"
        try:
            if plan["type"] == "email":
                make_draft(job, plan["email"], write_note(job, engine))
                say(f"Email draft ready: {name}")
                continue
            if plan["type"] != "open":
                db.note_application(job, db.NEEDS_YOU, plan["why"])
                say(f"Needs you: {name}")
                continue
            browser.open(plan["link"])
            form = browser.read(job, engine)
            asks = [f["label"] for f in form["fields"] if f["needs_you"]]
            if not form.get("can_submit") or asks:
                db.note_application(job, db.NEEDS_YOU, "Needs your answer: " + "; ".join(asks[:4]) if asks else form["why"])
                say(f"Needs you: {name}")
                continue
            if stopped():  # reading can take a while, so check again right before sending
                say("Stopped. Nothing else will be sent.")
                break
            result = browser.send(job, form["fields"], automatic=True, limit=limit)
            sent += result["status"] == db.SUBMITTED
            say(f"{result['status']}: {name}")
        except (db.DailyLimit, EngineError) as e:
            say(str(e))
            break
        except (ApplyError, db.AlreadyApplied) as e:
            db.note_application(job, db.NEEDS_YOU, str(e))
            say(f"Needs you: {name}")
    say(f"Finished. {sent} submitted with proof.")
    return sent
