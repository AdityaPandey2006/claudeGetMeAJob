"""Work out an answer for each form field from the profile, saved answers and resume. Never from guesses."""
import re

from .. import db
from ..resume import STRINGS, fill_prompt, nullable, obj, quoted

SENSITIVE = re.compile(
    r"graduat|notice period|work (permit|authori[sz])|authori[sz]ed to work|legally|visa|sponsor|citizen|national(ity)?\b|"
    r"disab|gender|\bsex\b|pronoun|\brace\b|ethnic|veteran|religio|marital|sexual|date of birth|\bdob\b|\bage\b|"
    r"salary|\bctc\b|compensation|stipend|expected pay|criminal|convict|certify|declar|consent|agree|acknowledg|terms|"
    r"privacy|previously (worked|employed|applied)|relative|clearance|available (from|to start)|start date|when can you|"
    r"relocat|passport|aadhaar|\bssn\b|national id", re.I)
AI_USE = re.compile(r"\b(ai|chatgpt|llm|artificial intelligence|language model|automated tools?)\b", re.I)
AI_USE_ASK = re.compile(r"\b(did|do|have|has|was|were|use|used|using|assist|help|generate|written)\b", re.I)

ANSWER_SCHEMA = obj({"answers": {"type": "array", "items": obj({
    "id": {"type": "string"}, "answer": nullable("string"), "evidence": STRINGS})}})

SIMPLE = [  # matched against the whole label, so "Company name" or "Emergency phone" never match
    (r"(first|given|preferred first)( name)?", lambda p: (p.get("name") or "").split(" ")[0]),
    (r"(last|family)( name)?|surname", lambda p: " ".join((p.get("name") or "").split(" ")[1:])),
    (r"(your |full |candidate |applicant )*name", lambda p: p.get("name")),
    (r"(your |personal )?e ?mail( address| id)?", lambda p: p.get("email")),
    (r"(your )?(phone|mobile|telephone|contact|cell)( phone)?( number| no)?", lambda p: p.get("phone")),
    (r"(your )?linked ?in( profile)?( url| link)?", lambda p: p.get("linkedin")),
    (r"(your )?git ?hub( profile)?( url| link)?", lambda p: p.get("github")),
    (r"(your )?(personal )?(website|portfolio)( website)?( url| link)?", lambda p: p.get("website") or p.get("github")),
    (r"(your |current )?(location|city)( city)?", lambda p: p.get("location")),
]


def plain(label):
    label = re.sub(r"\((required|optional)\)|\*|\brequired\b|\boptional\b", " ", label or "", flags=re.I)
    return re.sub(r"\W+", " ", label.lower()).strip()


def about_ai(label):
    return bool(AI_USE.search(label) and AI_USE_ASK.search(label) and re.search(r"applica|answer|resume|cover|respon",
                                                                                label, re.I))


def match_option(value, options):
    """The option that means the same thing, or None. Never the 'nearest' one."""
    v = plain(str(value))
    exact = [o for o in options if plain(o) == v]
    if exact:
        return exact[0]
    begins = [o for o in options if v in ("yes", "no") and plain(o).split(" ")[:1] == [v]]
    return begins[0] if len(begins) == 1 else None


def resolve(fields, job, profile, resume_text, resume_file, engine):
    """Add answer, source and needs_you to every field."""
    out, open_questions = [], []
    files = [f for f in fields if f["kind"] == "file"]
    for f in fields:
        r = {**f, "answer": None, "source": "", "needs_you": False, "hint": ""}
        out.append(r)
        label = plain(f["label"])
        if f["kind"] == "file":
            is_resume = re.search(r"resume|résumé|\bcv\b|curriculum", f"{f['label']} {f.get('name', '')}", re.I)
            if resume_file and (is_resume or len(files) == 1):
                r.update(answer=str(resume_file), source="Your resume")
            elif f["required"]:
                r.update(needs_you=True, hint="This form wants another file. Attach it in the browser window.")
            continue
        if f["kind"] not in ("radio", "multi", "checkbox"):
            known = next((v for p, get in SIMPLE if re.fullmatch(p, label) and (v := get(profile))), None)
            if known:
                option = match_option(known, f["options"]) if f.get("options") else known
                if option:
                    r.update(answer=option, source="Your details")
                    continue
        saved = db.answer_for(f["label"])
        if saved is not None:
            if f["kind"] == "multi":
                picked = [o for s in saved.split("\n") if (o := match_option(s, f["options"]))]
                value = picked or None
            else:
                value = match_option(saved, f["options"]) if f.get("options") else saved
            if value:
                r.update(answer=value, source="Your saved answer")
                continue
        if about_ai(f["label"]):
            r.update(needs_you=f["required"], hint="Answer truthfully. This app uses AI to help fill in applications.")
        elif SENSITIVE.search(f["label"]) or f["kind"] in ("checkbox", "multi", "date"):
            r.update(needs_you=f["required"], hint="Only you can answer this. It will be remembered.")
        elif engine and f["label"]:
            open_questions.append(r)
        else:
            r["needs_you"] = f["required"]
    if open_questions:
        ask_ai(open_questions, job, resume_text, engine)
    return out


def ask_ai(questions, job, resume_text, engine):
    saved = db.answers()
    data = {"job": {"title": job["title"], "company": job["company"], "text": job["description"][:6000]},
            "resume": resume_text, "saved_answers": saved,
            "questions": [{"id": q["id"], "question": q["label"], "options": q.get("options"),
                           "max_characters": q.get("max")} for q in questions]}
    replies = {a["id"]: a for a in engine.ask(fill_prompt("answers", data), ANSWER_SCHEMA)["answers"]}
    for q in questions:
        a = replies.get(q["id"]) or {}
        answer = (a.get("answer") or "").strip()
        # No real quote from the resume or saved answers means it can't be trusted.
        if answer and quoted(a.get("evidence") or [], resume_text, *saved.values()):
            if q.get("options"):
                answer = match_option(answer, q["options"])
            if answer and not (q.get("max") and len(answer) > q["max"]):
                q.update(answer=answer, source="Written by AI from your resume. Please check it")
                continue
        q.update(needs_you=q["required"], hint="Your resume doesn't answer this. It will be remembered.")
