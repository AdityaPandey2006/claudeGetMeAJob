import email
import email.policy

import pytest

from jobpilot import db
from jobpilot.apply import ApplyError, apply_automatically
from jobpilot.apply.answers import match_option, resolve
from jobpilot.apply.classify import classify, safe_link
from jobpilot.apply.forms import CONFIRMED
from jobpilot.apply.mail import make_draft, write_note

from .conftest import PROFILE, RESUME, FakeAI, job

WHY = {"Why do you want this internship? *": {"answer": "I built a recipe site.", "evidence": ["Built a recipe site"]}}


def ready(browser, employer, path, ai=None):
    j = job(apply_link=employer.at(path))
    browser.open(j["apply_link"])
    return j, browser.read(j, ai or FakeAI(answers=WHY), wait=6)


def test_plain_form_is_filled_sent_and_proven(person, employer, browser):
    j, form = ready(browser, employer, "/plain")
    assert form["type"] == "open" and employer.sent == []  # reading sends nothing
    assert browser.fill(form["fields"]) == [] and employer.sent == []  # neither does filling
    done = browser.send(j, form["fields"])
    assert done["status"] == db.SUBMITTED and "Thank you for applying" in done["detail"]
    assert employer.sent == [{"name": "Priya Example", "email": "priya@example.com", "resume": "priya.pdf",
                              "website_trap": ""}]
    browser.open(j["apply_link"])
    again = browser.read(j, None)
    with pytest.raises(db.AlreadyApplied):
        browser.send(j, again["fields"])
    assert len(employer.sent) == 1


def test_late_form_inside_a_frame(person, employer, browser):
    j, form = ready(browser, employer, "/framed")
    assert browser.send(j, form["fields"])["status"] == db.SUBMITTED


def test_questions_only_the_user_can_answer(person, employer, browser):
    j, form = ready(browser, employer, "/questions")
    by = {f["label"].split(" *")[0]: f for f in form["fields"]}
    assert by["Why do you want this internship?"]["answer"] == "I built a recipe site."
    asks = {name for name, f in by.items() if f["needs_you"]}
    assert asks == {"Graduation year", "Do you need a visa?", "I agree to the terms"}
    with pytest.raises(ApplyError, match="Nothing was sent"):
        browser.send(j, form["fields"])
    for q, a in (("Graduation year *", "2029"), ("Do you need a visa? *", "No"), ("I agree to the terms", "Yes")):
        db.save_answer(q, a)
    form = browser.read(j, FakeAI(answers=WHY))
    assert not any(f["needs_you"] for f in form["fields"])
    assert browser.send(j, form["fields"])["status"] == db.SUBMITTED
    assert employer.sent[0]["grad"] == "2029" and employer.sent[0]["visa"] == "n" and employer.sent[0]["terms"] == "on"


def test_custom_dropdown(person, employer, browser):
    j, form = ready(browser, employer, "/dropdown")
    country = next(f for f in form["fields"] if f["kind"] == "combobox")
    assert country["options"] == ["India", "Indiana"] and country["needs_you"]
    country["answer"] = "India"
    assert browser.send(j, form["fields"])["status"] == db.SUBMITTED and employer.sent[0]["country"] == "India"


@pytest.mark.parametrize("path,status", [("/error", db.FAILED), ("/mixed", db.FAILED), ("/silent", db.NOT_CONFIRMED)])
def test_never_claims_success_without_proof(person, employer, browser, monkeypatch, path, status):
    from jobpilot.apply import forms
    real = forms.press_submit
    monkeypatch.setattr(forms, "press_submit", lambda page, frame: real(page, frame, wait=3))
    j, form = ready(browser, employer, path)
    assert browser.send(j, form["fields"])["status"] == status


def test_captcha_is_left_to_the_user(person, employer, browser):
    j, form = ready(browser, employer, "/captcha")
    assert form["type"] == "captcha" and not form["can_submit"]
    assert browser.fill(form["fields"]) == []
    with pytest.raises(ApplyError, match="human check"):
        browser.send(j, form["fields"])
    assert employer.sent == [] and db.application(j["key"]) is None


def test_login_page_is_left_to_the_user(person, employer, browser):
    assert ready(browser, employer, "/login")[1]["type"] == "login"


def test_automatic_mode(person, employer, browser):
    jobs = [job(company=c, apply_link=employer.at(p), text=t) for c, p, t in (
        ("A", "/plain", "x"), ("B", "/captcha", "x"), ("C", "/questions", "x"), ("D", "/plain", "x"), ("E", "/plain", "x"))]
    jobs.insert(0, job(company="Mail", text="Send your resume to jobs@mail.example"))
    said = []
    assert apply_automatically(browser, jobs, FakeAI(answers=WHY), said.append, lambda: False, limit=2) == 2
    states = {a["company"]: a["status"] for a in db.applications()}
    assert states == {"Mail": db.DRAFTED, "A": db.SUBMITTED, "B": db.NEEDS_YOU, "C": db.NEEDS_YOU, "D": db.SUBMITTED}
    assert "limit of 2" in " ".join(said) and len(employer.sent) == 2


def test_stop_button(person, employer, browser):
    j = job(apply_link=employer.at("/plain"))
    assert apply_automatically(browser, [j], FakeAI(), lambda t: None, lambda: True, 10) == 0 and employer.sent == []


def test_a_crash_while_sending_is_never_retried_silently():
    j = job()
    db.begin_application(j)
    db.recover_interrupted()
    assert db.application(j["key"])["status"] == db.NOT_CONFIRMED
    with pytest.raises(db.AlreadyApplied):
        db.begin_application(j)


def field(label, kind="text", **f):
    return {"id": label, "label": label, "kind": kind, "required": True, **f}


def test_unproven_ai_answers_are_not_used():
    ai = FakeAI(answers={"Years of Rust?": {"answer": "Five", "evidence": ["five years of Rust"]}})
    f = resolve([field("Years of Rust?")], job(), PROFILE, RESUME, None, ai)[0]
    assert f["answer"] is None and f["needs_you"]


@pytest.mark.parametrize("label", [
    "Expected salary", "Notice period", "Gender", "Are you legally authorized to work in India?",
    "Do you have a disability?", "When will you graduate?", "Did you use AI to write your application?"])
def test_sensitive_questions_never_go_to_the_ai(label):
    ai = FakeAI(answers={label: {"answer": "Yes", "evidence": ["Python, React"]}})
    f = resolve([field(label)], job(), PROFILE, RESUME, None, ai)[0]
    assert f["needs_you"] and f["answer"] is None and not ai.prompts


def test_similar_labels_are_not_confused():
    out = resolve([field("Company name"), field("Emergency contact phone"), field("First Name"), field("Email Address *")],
                  job(), PROFILE, RESUME, None, None)
    assert [f["answer"] for f in out] == [None, None, "Priya", "priya@example.com"]


def test_options_must_really_match():
    assert match_option("yes", ["Yes, I am", "No"]) == "Yes, I am"
    assert match_option("maybe", ["Yes", "No"]) is None
    assert match_option("no", ["None of these", "Nothing"]) is None


@pytest.mark.parametrize("posting,kind", [
    ({"apply_link": "https://acme.example.com/apply"}, "open"),
    ({"apply_link": "https://in.indeed.com/apply", "board": "indeed"}, "manual"),
    ({"url": "https://www.linkedin.com/jobs/1"}, "manual"),
    ({"board": "unstop"}, "login"),
    ({"text": "Email your CV to hr@acme.example."}, "email"),
    ({"apply_link": "file:///etc/passwd"}, "click"),
])
def test_classify(posting, kind):
    assert classify(job(**posting))["type"] == kind


@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)", "http://localhost:1", "http://127.0.0.1",
                                 "http://192.168.1.1", "http://169.254.169.254/x", "http://router", "", None])
def test_unsafe_links(url):
    assert not safe_link(url)


def test_confirmation_words():
    assert CONFIRMED.search("Your application has been submitted.")
    assert CONFIRMED.search("Thanks for applying")
    for text in ("Your application was not submitted", "Submit your application", "application could not be sent"):
        assert not CONFIRMED.search(text)


def test_email_draft(person):
    j = job(text="Send your resume to jobs@acme.example")
    path = make_draft(j, "jobs@acme.example", write_note(j, FakeAI()))
    m = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    assert m["To"] == "jobs@acme.example" and [a.get_filename() for a in m.iter_attachments()] == ["priya.pdf"]
    assert db.application(j["key"])["status"] == db.DRAFTED
