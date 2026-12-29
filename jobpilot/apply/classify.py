"""Decide how each job can be applied to, before opening anything."""
import ipaddress
import os
import re
from urllib.parse import urlparse

# These sites' terms forbid automation, so the app only ever hands over the link.
HANDS_OFF = ("linkedin.com", "indeed.com", "glassdoor.com")
LOGIN_BOARDS = ("naukri", "unstop", "instahyre", "shine", "internshala", "wellfound", "foundit", "cutshort")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
EMAIL_ASK = re.compile(r"(?:send|e-?mail|mail|share|forward|submit|apply|drop|write)\b[^\n]{0,120}?"
                       r"([\w.+-]+@[\w-]+(?:\.[\w-]+)+)", re.I)

LABELS = {"open": "Web form", "login": "Needs your sign-in", "email": "By email", "manual": "Apply yourself",
          "captcha": "Form with a human check", "click": "Web form, one click away"}


def host_of(url):
    return (urlparse(url or "").hostname or "").lower()


def hands_off(url):
    host = host_of(url)
    return any(re.search(rf"(^|\.){re.escape(h.split('.')[0])}\.", host) for h in HANDS_OFF)


def safe_link(url):
    """Links come from strangers. Only ordinary websites are allowed, never files or this computer."""
    parts = urlparse(url or "")
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if os.environ.get("JOBPILOT_ALLOW_LOCAL"):  # used by the tests' fake form
        return True
    if parts.hostname == "localhost" or parts.hostname.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        return ipaddress.ip_address(parts.hostname).is_global
    except ValueError:
        return "." in parts.hostname


def email_in(job):
    m = EMAIL_ASK.search(job["description"])
    if m:
        return m[1].rstrip(".")
    return next((e for e in job.get("emails") or [] if EMAIL.fullmatch(e)), None)


def classify(job):
    """{type, link, email, why}"""
    link, email = job.get("apply_link"), email_in(job)
    if link and safe_link(link) and not hands_off(link):
        return {"type": "open", "link": link, "email": email, "why": "The employer has its own application page."}
    if email:
        return {"type": "email", "link": job["url"], "email": email, "why": f"The posting asks for email to {email}."}
    board = job.get("board") or ""
    if hands_off(job["url"]) or board in ("linkedin", "indeed", "glassdoor"):
        return {"type": "manual", "link": job["url"], "email": None,
                "why": "This site doesn't allow automatic applications, so apply there yourself."}
    if board in LOGIN_BOARDS:
        return {"type": "login", "link": job["url"], "email": None, "why": f"You need to sign in to {board.title()}."}
    return {"type": "click", "link": job["url"], "email": None,
            "why": "Open the page and click Apply. The app can help once the form is showing."}
