"""Search, remove duplicates, filter, read, score, rank. Used by the web page and the command line alike."""
import hashlib
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

from . import db
from .engines import EngineError, UsageLimit
from .filters import basic_fit, check_dates, find_duration, find_start, pay_text, quick_filter, without_injections
from .resume import STRINGS, fill_prompt, nullable, obj, quoted
from .sources import Blocked, SourceError, all_sources, blocked_help, company_key
from .paths import in_cloud

GOOD_FIT, BASIC_FIT = 60, 35
BATCH, PARALLEL, PER_COMPANY = 5, 3, 2
PROMPT_VERSION = 1

DEFAULT_WANT = {"kinds": ["internship"], "mode": "either", "country": "", "city": "", "count": 20, "roles": [],
                "unavailable": [], "min_pay": 0, "min_pay_currency": "", "min_pay_period": "month", "avoid": [],
                "linkedin": False, "goal": "list"}

SCORE_SCHEMA = obj({"results": {"type": "array", "items": obj({
    "id": {"type": "string"}, "fit": {"type": "integer"}, "evidence": STRINGS, "gaps": STRINGS,
    "eligible": {"type": "string", "enum": ["yes", "no", "unclear"]}, "eligibility_note": {"type": "string"},
    "actual_kind": {"type": "string", "enum": ["internship", "job", "unclear"]},
    "actual_work_mode": {"type": "string", "enum": ["remote", "hybrid", "onsite", "unclear"]},
    "duration_months": nullable("number"), "start_date": nullable("string"), "pay": {"type": "string"},
    "asks_for_money": {"type": "boolean"}, "warnings": STRINGS, "reason": {"type": "string"},
})}})


class WantError(ValueError):
    """Something the user asked for doesn't make sense. The message says what."""


def clean_want(raw):
    """Check and tidy the user's choices, whichever interface they came from."""
    w = {**DEFAULT_WANT, **{k: v for k, v in raw.items() if k in DEFAULT_WANT and v is not None}}
    unknown = set(raw) - set(DEFAULT_WANT)
    if unknown:
        raise WantError(f"Unknown settings: {', '.join(sorted(unknown))}")
    if not w["kinds"] or set(w["kinds"]) - {"internship", "job"}:
        raise WantError("Choose internships, jobs or both.")
    if w["mode"] not in ("remote", "onsite", "either"):
        raise WantError("Choose remote, on-site or either.")
    w["roles"] = [r.strip() for r in w["roles"] if r.strip()][:8]
    if not w["roles"]:
        raise WantError("Add at least one job title to search for.")
    w["country"] = w["country"].strip().lower()
    if w["country"] and not (len(w["country"]) == 2 and w["country"].isalpha()):
        raise WantError("Use a two-letter country code, such as in, us or gb.")
    try:
        w["count"] = min(max(int(w["count"]), 1), 100)
        w["min_pay"] = max(float(w["min_pay"] or 0), 0)
        ranges = [(date.fromisoformat(a), date.fromisoformat(b)) for a, b in w["unavailable"]]
    except (TypeError, ValueError) as e:
        raise WantError("Check the numbers and dates. Dates look like 2027-01-31.") from e
    if any(b < a for a, b in ranges):
        raise WantError("An end date is before its start date.")
    w["unavailable"] = [[a.isoformat(), b.isoformat()] for a, b in ranges]
    if w["min_pay"] and len(w["min_pay_currency"].strip()) != 3:
        raise WantError("Add the currency for your minimum pay, such as INR or USD.")
    w["min_pay_currency"] = w["min_pay_currency"].strip().upper()
    if w["min_pay_period"] not in ("hour", "week", "month", "year"):
        raise WantError("Minimum pay must be per hour, week, month or year.")
    return w


class Finder:
    def __init__(self, want, profile, resume_text, engine, say=lambda text: None, stopped=lambda: False,
                 sources=None):
        self.want, self.profile, self.resume, self.engine = want, profile, resume_text, engine
        self.say, self.stopped = say, stopped
        self.sources = all_sources(want["linkedin"]) if sources is None else sources
        self.seen, self.pool, self.fits, self.excluded, self.similar = {}, [], [], [], {}
        self.companies, self.problems, self.blocked = Counter(), [], []
        self.read = self.scored = 0
        # Reading costs the user's plan, so stop somewhere sensible and say so.
        self.max_scored = max(60, want["count"] * 6)

    # --- searching ---

    def streams(self):
        """For each source, one page generator per (kind, role), used in turn."""
        return {s: [s.pages(self.want, role, kind) for kind in self.want["kinds"] for role in self.want["roles"]]
                for s in self.sources}

    def fetch(self, source, pages):
        """One page from the next search on this source. Runs in a thread, one per source."""
        while pages:
            gen = pages.pop(0)
            try:
                jobs = next(gen, None)
            except Blocked:
                pages.clear()
                return [], ("blocked", source)
            except SourceError as e:
                pages.clear()
                return [], ("problem", str(e))
            if jobs is not None:
                pages.append(gen)
                return jobs, None
        return [], None

    def search_round(self, streams):
        live = [(s, p) for s, p in streams.items() if p]
        if not live:
            return False
        with ThreadPoolExecutor(len(live)) as pool:
            replies = list(pool.map(lambda x: self.fetch(*x), live))
        for jobs, problem in replies:
            if problem and problem[0] == "blocked":
                self.blocked.append(problem[1])
            elif problem:
                self.problems.append(problem[1])
            for j in jobs:
                self.take(j)
        self.pool.sort(key=lambda j: -j["basic"][0])
        self.say(f"Found {self.read} postings so far, {len(self.pool)} worth reading closely")
        return True

    def take(self, job):
        old = self.seen.get(job["key"])
        if old:
            # Same job on another site: keep the more useful link and the longer text.
            old["apply_link"] = old["apply_link"] or job["apply_link"]
            if len(job["description"]) > len(old["description"]):
                old["description"] = job["description"]
            old["also_on"] = sorted({*old.get("also_on", []), job["url"]} - {old["url"]})
            return
        self.seen[job["key"]] = job
        self.read += 1
        done = db.application(job["key"])
        if done and done["status"] in db.BLOCKING:
            return self.leave_out(job, f"You already applied ({done['status']})")
        reason, job["warnings"] = quick_filter(job, self.want)
        if reason:
            return self.leave_out(job, reason)
        job["basic"] = basic_fit(job, self.profile, self.want["roles"])
        self.pool.append(job)

    def leave_out(self, job, reason):
        self.excluded.append({"title": job["title"], "company": job["company"], "url": job["url"], "reason": reason})

    # --- scoring ---

    def cache_key(self, job):
        parts = [PROMPT_VERSION, self.engine.name, job["key"], job["description"], self.resume, self.profile]
        return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()

    def ask_ai(self, jobs):
        """Score one batch, using cached results where the posting and resume haven't changed."""
        scores = {j["key"]: c for j in jobs if (c := db.cached_score(self.cache_key(j)))}
        todo = [j for j in jobs if j["key"] not in scores]
        if todo:
            postings = [{"id": j["key"], "title": without_injections(j["title"])[0], "company": j["company"],
                         "location": j["location"], "label_kind": j["kind"], "label_work_mode": j["work_mode"],
                         "pay_label": pay_text(j["salary"]),
                         "text": without_injections(j["description"])[0][:7000]} for j in todo]
            person = {"resume": self.resume, "confirmed_details": {
                k: self.profile.get(k) for k in ("location", "education", "is_student", "graduation_year")},
                "home_country": self.want["country"]}
            reply = self.engine.ask(fill_prompt("score", {"person": person, "postings": postings}), SCORE_SCHEMA)
            for r in reply["results"]:
                job = next((j for j in todo if j["key"] == r["id"]), None)
                if job:
                    r["fit"] = min(max(r["fit"], 0), 100)
                    r["evidence"] = quoted(r["evidence"], self.resume)  # drop anything not really in the resume
                    scores[r["id"]] = r
                    db.cache_score(self.cache_key(job), r)
        return scores

    def score_round(self):
        size = BATCH * PARALLEL
        # Don't read more than we could need: about twice what's still missing.
        size = min(size, max(BATCH, 2 * (self.want["count"] - len(self.fits))), self.max_scored - self.scored)
        chosen, self.pool = self.pool[:size], self.pool[size:]
        fresh = []
        for j in chosen:
            if self.companies[company_key(j["company"])] >= PER_COMPANY and j["company"]:
                self.group(j)
            else:
                fresh.append(j)
        if not fresh:
            return
        if not self.engine:
            for j in fresh:
                self.accept(j, self.basic_score(j))
            return
        batches = [fresh[i:i + BATCH] for i in range(0, len(fresh), BATCH)]
        failures = []

        def one(batch):
            try:
                return self.ask_ai(batch)
            except EngineError as e:
                failures.append(e)
                return {}
        with ThreadPoolExecutor(PARALLEL) as pool:
            scores = {k: v for part in pool.map(one, batches) for k, v in part.items()}
        for j in fresh:
            if j["key"] in scores:
                self.scored += 1
                self.accept(j, scores[j["key"]])
            else:
                self.pool.append(j)  # not judged, so not lost
        if failures:
            raise next((f for f in failures if isinstance(f, UsageLimit)), failures[0])
        if len(scores) < len(fresh):
            missing = {j["key"] for j in fresh} - set(scores)
            self.pool = [j for j in self.pool if j["key"] not in missing]  # skipped by the AI: don't loop on it
        self.say(f"Read {self.scored} postings, {len(self.fits)} fit you")

    def basic_score(self, job):
        fit, hits = job["basic"]
        text = job["description"]
        start = find_start(text)
        return {"fit": fit, "evidence": hits[:5], "gaps": [], "eligible": "unclear",
                "eligibility_note": "Not checked. Read the posting's requirements.", "actual_kind": "unclear",
                "actual_work_mode": "unclear", "duration_months": find_duration(text),
                "start_date": start.isoformat() if start else None, "pay": pay_text(job["salary"]),
                "asks_for_money": False, "warnings": [],
                "reason": f"Mentions {len(hits)} of your skills." if hits else "The title matches your search."}

    def accept(self, job, s):
        """Final decision, made by code from the facts the AI pulled out."""
        want = self.want
        kind = s["actual_kind"] if s["actual_kind"] != "unclear" else job["kind"]
        mode = s["actual_work_mode"] if s["actual_work_mode"] != "unclear" else job["work_mode"]
        dates, dates_note = check_dates(s["duration_months"] or find_duration(job["description"]), s["start_date"],
                                        want["unavailable"], kind or "internship")
        if s["asks_for_money"]:
            return self.leave_out(job, "Asks for a fee or deposit. Real employers don't charge you to work")
        if s["eligible"] == "no":
            return self.leave_out(job, f"You're not eligible: {s['eligibility_note']}")
        if dates == "clashes":
            return self.leave_out(job, dates_note)
        if kind and kind not in want["kinds"]:
            return self.leave_out(job, "It's really an internship" if kind == "internship" else "It's really a regular job")
        if want["mode"] == "remote" and mode in ("hybrid", "onsite"):
            return self.leave_out(job, "Not really remote")
        if want["mode"] == "onsite" and mode == "remote":
            return self.leave_out(job, "Remote, but you asked for on-site")
        if s["fit"] < (GOOD_FIT if self.engine else BASIC_FIT):
            return self.leave_out(job, f"Weak fit ({s['fit']}): {s['reason']}")
        company = company_key(job["company"])
        if job["company"] and self.companies[company] >= PER_COMPANY:
            return self.group(job)
        self.companies[company] += 1
        warnings = [w for w in job["warnings"] if w != "Pay not listed." or s["pay"] == "Not listed"]
        checks = []
        if dates == "unclear":
            checks.append(dates_note)
        if s["eligible"] == "unclear":
            checks.append(s["eligibility_note"])
        if want["mode"] == "remote" and mode != "remote":
            checks.append("Check that it's really remote.")
        self.fits.append({
            **{k: job[k] for k in ("key", "title", "company", "url", "apply_link", "source", "board", "location",
                                   "deadline", "posted", "description", "emails")},
            "also_on": job.get("also_on", []), "slug": job.get("slug"), "kind": kind, "work_mode": mode,
            "fit": s["fit"], "evidence": s["evidence"], "gaps": s["gaps"], "eligible": s["eligible"],
            "dates": dates, "pay": pay_text(job["salary"]) if job["salary"] else s["pay"],
            "warnings": list(dict.fromkeys(warnings + s["warnings"])), "checks": [c for c in checks if c],
            "reason": s["reason"], "method": "ai" if self.engine else "basic"})

    def group(self, job):
        self.similar.setdefault(company_key(job["company"]), []).append({"title": job["title"], "url": job["url"]})

    # --- the whole run ---

    def run(self):
        streams, state, note = self.streams(), "done", ""
        self.say("Searching for postings")
        try:
            while len(self.fits) < self.want["count"]:
                if self.stopped():
                    state, note = "stopped", "You stopped the search."
                    break
                if len(self.pool) < BATCH * PARALLEL and self.search_round(streams):
                    continue
                if not self.pool:
                    break
                if self.scored >= self.max_scored:
                    state, note = "capped", (f"Stopped after reading {self.scored} postings closely, to save your AI "
                                             "usage. Search again to carry on: finished postings won't be read twice.")
                    break
                self.score_round()
        except UsageLimit as e:
            state, note = "paused", (f"{e} Your progress is saved. Search again once the limit resets and it will "
                                     "carry on from here.")
        except EngineError as e:
            state, note = "paused", f"{e} Your progress is saved. Try again in a moment."
        return self.finish(state, note)

    def finish(self, state, note):
        jobs = sorted(self.fits, key=lambda j: (-j["fit"], j["dates"] != "fits"))[:self.want["count"]]
        for j in jobs:
            j["similar"] = self.similar.get(company_key(j["company"]), [])[:10]
        hosts = [h for s in self.blocked for h in s.hosts]
        result = {
            "jobs": jobs, "excluded": self.excluded, "state": state, "asked": self.want["count"],
            "read": self.read, "scored": self.scored, "method": "ai" if self.engine else "basic",
            "problems": self.problems, "blocked": hosts,
            "blocked_help": blocked_help(hosts, in_cloud()) if hosts else "",
            "message": self.explain(jobs, state, note, hosts), "at": datetime.now().isoformat(timespec="minutes")}
        db.save_jobs(jobs)
        db.put("results", result)
        self.say(result["message"])
        return result

    def explain(self, jobs, state, note, hosts):
        """Say honestly what happened, and never blame 'no jobs' when a site was blocked."""
        if len(hosts) and not self.read:
            return "No sites could be searched, because the network blocked them. This doesn't mean there are no jobs."
        text = f"Found {len(jobs)} of the {self.want['count']} you asked for."
        if len(jobs) >= self.want["count"]:
            return f"Found {len(jobs)} that fit, from {self.read} postings."
        if note:
            return f"{text} {note}"
        text += f" That's every match in the {self.read} postings we could reach."
        if hosts:
            text += " Some sites were blocked, so there may be more."
        if self.excluded:
            counts = Counter(e["reason"].split(":")[0].split(" (")[0] for e in self.excluded).most_common(3)
            text += " Most common reasons for leaving postings out: " + \
                "; ".join(f"{r.lower()} ({n})" for r, n in counts) + "."
        return text + " To see more, " + ", or ".join(self.loosen()) + "."

    def loosen(self):
        w, tips = self.want, []
        if len(w["roles"]) < 4:
            tips.append("add more job titles")
        if w["mode"] != "either":
            tips.append(f"allow jobs that aren't {'remote' if w['mode'] == 'remote' else 'on-site'}")
        if w["min_pay"]:
            tips.append("lower your minimum pay")
        if w["country"]:
            tips.append("leave the country blank to search everywhere")
        if len(w["kinds"]) == 1:
            tips.append("include both jobs and internships")
        return tips[:3] or ["try different job titles"]


def find(say=print, stopped=lambda: False, engine=None):
    """Run with whatever is saved. Both interfaces call this."""
    want, resume, profile = db.get("want"), db.get("resume"), db.get("profile")
    if not resume:
        raise WantError("Add your resume first.")
    if not db.get("profile_confirmed"):
        raise WantError("Check and confirm your details first, especially whether you're a student.")
    if not want:
        raise WantError("Say what you're looking for first.")
    return Finder(clean_want(want), profile, resume["text"], engine, say, stopped).run()
