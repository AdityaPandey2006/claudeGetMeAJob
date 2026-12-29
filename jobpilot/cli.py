"""The `jobpilot` command. The cloud version runs entirely on this; the web page uses the same code underneath."""
import argparse
import json
import sys
from pathlib import Path

from . import __version__, db
from .paths import in_cloud, tools_dir


class Stop(Exception):
    pass


def show(data):
    print(json.dumps(data, indent=1, ensure_ascii=False))


def need_job(key):
    job = db.job(key)
    if not job:
        raise Stop(f"No job with the id {key}. Run `jobpilot results` to see the ids.")
    return job


def check(_):
    from . import engines
    from .sources import blocked_help, check_sources
    ready = engines.choose()
    print(f"AI: {ready.label if ready else 'none, so results use basic matching'}")
    for e in engines.detect():
        if not (e["installed"] and e["signed_in"]):
            print(f"  {e['label']}: {'not signed in' if e['installed'] else 'not installed'}. {e['help']}")
    if engines.billing_warning():
        print("Warning: " + engines.billing_warning())
    states = check_sources()
    for s in states:
        print(f"{s['label']}: {'reachable' if s['state'] == 'ok' else s['state'].upper()} ({s['host']})")
    bad = [s["host"] for s in states if s["state"] != "ok"]
    if bad:
        print("\n" + blocked_help(bad, in_cloud()))
        raise Stop("Fix the sites above first. Otherwise results will be missing jobs.")


def resume(a):
    from . import engines
    from .resume import save_upload
    path = Path(a.file)
    if not path.is_file():
        raise Stop(f"There's no file at {path}.")
    show(save_upload(path.name, path.read_bytes(), engines.choose()))
    print("\nCheck these details with the person, especially is_student and graduation_year. "
          "Then run `jobpilot profile --confirm`.")


def profile(a):
    current = db.get("profile")
    if not current:
        raise Stop("Add a resume first: jobpilot resume FILE")
    if a.set:
        changes = json.loads(a.set)
        unknown = set(changes) - set(current)
        if unknown:
            raise Stop(f"Unknown details: {', '.join(sorted(unknown))}")
        current.update(changes)
        db.put("profile", current)
    if a.confirm:
        db.put("profile_confirmed", True)
    show(current)


def want(a):
    from .pipeline import clean_want
    if a.set:
        db.put("want", clean_want({**(db.get("want") or {}), **json.loads(a.set)}))
    show(db.get("want") or "Nothing saved yet")


def print_results(r):
    if not r:
        raise Stop("No results yet. Run `jobpilot find`.")
    status = {x["job_key"]: x["status"] for x in db.applications()}
    print(f"\n{r['message']}")
    if r["method"] == "basic":
        print("Basic matching, no AI: requirements and eligibility weren't checked.")
    if r["blocked_help"]:
        print("\n" + r["blocked_help"])
    for p in r["problems"]:
        print("Note: " + p)
    from .apply.classify import LABELS, classify
    for i, j in enumerate(r["jobs"], 1):
        print(f"\n{i}. {j['title']} at {j['company'] or 'unnamed company'}  [fit {j['fit']}]  id {j['key']}")
        print(f"   {j['reason']}")
        print(f"   Pay: {j['pay']}. Deadline: {j['deadline'] or 'not listed'}. How to apply: {LABELS[classify(j)['type']]}")
        for x in j["warnings"]:
            print(f"   Warning: {x}")
        for x in j["checks"]:
            print(f"   Check first: {x}")
        if j["key"] in status:
            print(f"   Status: {status[j['key']]}")
        print(f"   {j['url']}")


def find(a):
    from . import engines, pipeline
    engine = None if a.basic else engines.choose()
    r = pipeline.find(say=lambda t: print(t, flush=True), engine=engine)
    show(r) if a.json else print_results(r)
    if r["blocked"] and not r["read"]:
        raise Stop("Job sites are blocked, so nothing could be searched.")


def results(a):
    r = db.get("results")
    if a.excluded:
        for x in (r or {}).get("excluded", []):
            print(f"- {x['title']} at {x['company']}: {x['reason']}")
    else:
        show(r) if a.json else print_results(r)


def apply(a):
    from . import engines
    from .apply import Browser, fingerprint
    from .apply.classify import classify
    from .apply.mail import make_draft, save_note, write_note
    job, engine = need_job(a.id), engines.choose()
    plan = classify(job)
    done = db.application(job["key"])
    if done and done["status"] in db.BLOCKING:
        raise Stop(f"Already recorded for this job: {done['status']}. {done['detail']}")
    if a.note:
        save_note(job, a.subject or f"Application: {job['title']}", Path(a.note).read_text(encoding="utf-8"))
    if plan["type"] == "email":
        note = write_note(job, engine)
        path = make_draft(job, plan["email"], note)
        print(f"{plan['why']}\nDraft saved, not sent: {path}\n\nTo: {plan['email']}\nSubject: {note['subject']}\n\n"
              f"{note['note']}\n\n{note['warning']}\nThe person must open the draft, check it and send it. Then run "
              f"`jobpilot status {job['key']} sent`, and check for a bounced email later.")
        return
    if plan["type"] != "open":
        db.note_application(job, db.NEEDS_YOU, plan["why"])
        note = write_note(job, engine)
        print(f"{plan['why']}\nLink: {plan['link']}\n\nReady to paste:\n\n{note['note']}\n{note['warning']}")
        return
    browser = Browser()
    try:
        browser.open(plan["link"])
        form = browser.read(job, None if a.send else engine)
        reviewed = db.get(f"form:{job['key']}") or {}
        for f in form["fields"]:
            if f["label"] in reviewed and (a.send or f["answer"] is None) and f["kind"] != "file":
                f.update(answer=reviewed[f["label"]], needs_you=False)
        code = fingerprint(form["fields"])
        db.put(f"form:{job['key']}", {f["label"]: f["answer"] for f in form["fields"] if f["answer"]})
        if a.send:
            if not form.get("can_submit"):
                raise Stop("Nothing was sent. " + form["why"])
            if a.send != code:
                raise Stop("Nothing was sent. The form or answers changed since they were approved. Run "
                           f"`jobpilot apply {a.id}` and review them again.")
            r = browser.send(job, form["fields"])
            print(f"{r['status']}. {r['detail']}")
            return
        print(f"{form['why']}\nLink: {form.get('url') or plan['link']}\n")
        for f in form["fields"]:
            print(f"- {f['label']}{' (required)' if f['required'] else ''}")
            if f.get("options"):
                print(f"    Choices: {' | '.join(f['options'][:30])}")
            shown = f["answer"] if f["answer"] else ("NEEDS AN ANSWER. " + f["hint"] if f["needs_you"] else "left blank")
            print(f"    {shown}" + (f"   [{f['source']}]" if f["answer"] else ""))
        asks = [f["label"] for f in form["fields"] if f["needs_you"]]
        if asks:
            print("\nAsk the person these, save each with `jobpilot answer \"QUESTION\" \"ANSWER\"`, then run this again.")
        elif form.get("can_submit"):
            print(f"\nNothing has been sent. Show the person every answer. Only if they approve:\n"
                  f"jobpilot apply {a.id} --send {code}")
        else:
            db.note_application(job, db.NEEDS_YOU, form["why"])
            print("\nThis one can't be sent from here. Give the person the link and the answers above to paste.")
    finally:
        browser.close()


def answer(a):
    if a.question and a.text is not None:
        db.save_answer(a.question, a.text)
        print("Saved.")
    else:
        show(db.answers())


def status(a):
    names = {"sent": db.SENT, "submitted": db.SUBMITTED, "failed": db.FAILED, "not-confirmed": db.NOT_CONFIRMED}
    db.set_application(need_job(a.id), names[a.status], "You told us this.")
    print(f"Recorded: {names[a.status]}." + (" Check your inbox for a bounced email in the next hour."
                                             if a.status == "sent" else ""))


def applications(_):
    for x in db.applications():
        print(f"{x['at'][:10]}  {x['status']:<14} {x['title']} at {x['company']}. {x['detail'] or ''}")


def tools(a):
    from . import tools as t
    listing = t.listing()
    if a.action == "list":
        print(f"Free disk space: {t.free_mb() / 1024:.1f} GB. All 15, fully set up: about "
              f"{sum(r['size_installed_mb'] for r in listing) / 1024:.0f} GB.\n")
        for r in listing:
            print(f"{'[installed] ' if r['installed'] else ''}{r['name']} ({r['size_installed_mb']} MB set up, {r['licence']})\n"
                  f"    {r['purpose']}")
        return
    names = [r["name"] for r in listing if r["installed"] == (a.action != "install")] if a.all else a.names
    if not names:
        raise Stop("Name a tool, or use --all.")
    if a.action == "install":
        chosen = [t.find_repo(n) for n in names]
        print("This downloads the source and runs nothing inside it:")
        for r in chosen:
            for c in t.commands(r):
                print("  " + " ".join(c))
        need = sum(r["size_installed_mb"] for r in chosen)
        print(f"Up to {need / 1024:.1f} GB once each tool's own setup is done. Free: {t.free_mb() / 1024:.1f} GB.")
        if not a.yes:
            if not sys.stdin.isatty():
                raise Stop("Nothing was downloaded. Show this to the person, and add --yes if they agree.")
            if input("Continue? [y/N] ").strip().lower() != "y":
                return
        for r in chosen:
            try:
                print(f"  Saved in {t.install(r['name'])}")
                if r["tier"] in (t.HEAVY, "core-api"):
                    print(f"  This is a full app, and we haven't tested it. Follow its own guide: {r['url']}")
            except t.ToolError as e:
                print(f"  {e}")
    elif a.action == "skills":
        for n in names:
            added, skipped = t.add_skills(n)
            print(f"{n}: added {', '.join(added) or 'nothing'}" +
                  (f". Kept your own: {', '.join(skipped)}" if skipped else ""))
    else:
        for n in names:
            kept = t.remove(n)
            print(f"Removed {n}." + (f" Kept files you changed: {', '.join(kept)}" if kept else ""))


def export(a):
    from .share import export as save
    print(f"Saved: {save(a.folder)}\nThis file has personal details. Download it, and never commit it to git.")


def load(a):
    from .share import load as bring_back
    print(f"Restored {bring_back(a.file)} applications, plus saved answers.")


def wipe(a):
    if not a.yes:
        raise Stop("This deletes your resume, answers, results and application history. Add --yes to go ahead.")
    db.wipe()
    print("Deleted all your data. Tools you installed are in " + str(tools_dir()) + ".")


def serve(a):
    from .app import run
    run(a.port, not a.no_open)


def build_parser():
    p = argparse.ArgumentParser(prog="jobpilot", description="Finds jobs that fit your resume and helps you apply.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    def add(name, action, text):
        s = sub.add_parser(name, help=text, description=text)
        s.set_defaults(run=action)
        return s
    s = add("serve", serve, "open the app in your browser")
    s.add_argument("--port", type=int, default=0)
    s.add_argument("--no-open", action="store_true")
    add("check", check, "check the AI sign-in and that job sites can be reached")
    add("resume", resume, "read a resume (PDF or DOCX)").add_argument("file")
    s = add("profile", profile, "show, correct or confirm the details read from the resume")
    s.add_argument("--set", metavar="JSON")
    s.add_argument("--confirm", action="store_true")
    add("want", want, "show or set what to look for").add_argument("--set", metavar="JSON")
    s = add("find", find, "search, filter and rank")
    s.add_argument("--basic", action="store_true", help="don't use AI")
    s.add_argument("--json", action="store_true")
    s = add("results", results, "show the last results")
    s.add_argument("--json", action="store_true")
    s.add_argument("--excluded", action="store_true", help="show what was left out and why")
    s = add("apply", apply, "prepare one application, and send it only with --send")
    s.add_argument("id")
    s.add_argument("--send", metavar="CODE", help="submit the exact answers that were reviewed")
    s.add_argument("--note", metavar="FILE", help="use this text as the cover note")
    s.add_argument("--subject")
    s = add("answer", answer, "save an answer for application forms, or list them all")
    s.add_argument("question", nargs="?")
    s.add_argument("text", nargs="?")
    s = add("status", status, "record what happened to an application")
    s.add_argument("id")
    s.add_argument("status", choices=["sent", "submitted", "failed", "not-confirmed"])
    add("applications", applications, "list applications and their status")
    s = add("tools", tools, "list, download or remove the 15 related projects")
    s.add_argument("action", choices=["list", "install", "skills", "remove"], nargs="?", default="list")
    s.add_argument("names", nargs="*")
    s.add_argument("--all", action="store_true")
    s.add_argument("--yes", action="store_true")
    add("export", export, "save results, drafts and history to one file").add_argument("folder", nargs="?")
    add("import", load, "load a file saved earlier").add_argument("file")
    add("wipe", wipe, "delete all your data").add_argument("--yes", action="store_true")
    return p


def main(argv=None):
    from .apply import ApplyError
    from .engines import EngineError
    from .pipeline import WantError
    from .resume import ResumeError
    from .tools import ToolError
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    a = build_parser().parse_args(argv)
    try:
        db.recover_interrupted() if a.command in ("apply", "serve") else None
        a.run(a)
    except (Stop, ApplyError, EngineError, WantError, ResumeError, ToolError, db.AlreadyApplied, db.DailyLimit) as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    except json.JSONDecodeError:
        print("That isn't valid JSON.", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
