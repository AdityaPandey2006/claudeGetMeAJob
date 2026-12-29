"""The local web page. Listens on this computer only, and only answers the browser it opened."""
import secrets
import socket
import threading
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote, urlparse

from fastapi import FastAPI, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import db, engines, pipeline, share, tools
from .apply import ApplyError, Browser, apply_automatically, fingerprint
from .apply.classify import LABELS, classify, safe_link
from .apply.mail import make_draft, save_note, write_note
from .paths import data_dir
from .resume import MAX_BYTES, ResumeError, save_upload
from .sources.jobspy_source import COUNTRIES

HERE = Path(__file__).parent
COOKIE = "jobpilot_session"


class Task:
    """One long job at a time, with plain-word progress the page can show."""

    def __init__(self):
        self.lines, self.running, self.next, self.kind = [], False, "/", ""
        self._stop, self._lock = threading.Event(), threading.Lock()

    def start(self, kind, work, then):
        with self._lock:
            if self.running:
                return False
            self.lines, self.running, self.next, self.kind = [], True, then, kind
            self._stop.clear()

        def go():
            try:
                work(self.lines.append, self._stop.is_set)
            except (pipeline.WantError, ApplyError, engines.EngineError, tools.ToolError) as e:
                self.lines.append(str(e))
                self.next = ""
            except Exception as e:
                self.lines.append(f"Something went wrong: {type(e).__name__}. Your progress is saved.")
                self.next = ""
                raise
            finally:
                self.running = False
        threading.Thread(target=go, daemon=True).start()
        return True

    def stop(self):
        self._stop.set()


def create_app(token, port, browser=None):
    browser = browser or Browser()
    task = Task()
    forms_open = {}  # job key -> the form as last read, held for review

    @asynccontextmanager
    async def lifespan(_):
        db.recover_interrupted()
        yield
        task.stop()
        browser.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=HERE / "static"))
    pages = Jinja2Templates(directory=HERE / "templates")  # escapes everything it prints
    pages.env.filters["weblink"] = lambda url: url if safe_link(url) else "#"
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    @app.middleware("http")
    async def guard(request: Request, call_next):
        def no(text):
            return PlainTextResponse(text, 403)
        if request.headers.get("host") not in hosts:
            return no("Wrong address.")
        if request.url.path == "/open":
            if not secrets.compare_digest(request.query_params.get("token", ""), token):
                return no("This link has expired. Start the app again.")
            r = RedirectResponse("/", 303)
            r.set_cookie(COOKIE, token, httponly=True, samesite="strict")
            return r
        if not secrets.compare_digest(request.cookies.get(COOKIE, ""), token):
            return no("Open the app using the link shown where you started it.")
        if request.method != "GET":
            origin = request.headers.get("origin")
            if not origin or urlparse(origin).netloc not in hosts:
                return no("This request came from another website, so it was refused.")
        r = await call_next(request)
        r.headers["Content-Security-Policy"] = ("default-src 'self'; form-action 'self'; frame-ancestors 'none'; "
                                                "base-uri 'none'; object-src 'none'")
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        r.headers["Cache-Control"] = "no-store"
        return r

    def page(request, name, **data):
        engine = engines.choose()
        base = {"engine": engine.label if engine else None, "task": task, "has_resume": bool(db.get("resume")),
                "confirmed": db.get("profile_confirmed"), "has_results": bool(db.get("results")),
                "message": request.query_params.get("m", ""), "path": request.url.path}
        return pages.TemplateResponse(request, f"{name}.html", {**base, **data})

    def go(url, message=""):
        return RedirectResponse(url + (f"?m={quote(message)}" if message else ""), 303)

    def window_free():
        if task.running and task.kind == "apply":
            raise ApplyError("Automatic applying is using the browser window. Stop it first, or wait.")

    def find_job(key):
        job = db.job(key)
        if not job:
            raise ApplyError("That job isn't in your results any more.")
        return job

    @app.exception_handler(ApplyError)
    @app.exception_handler(engines.EngineError)
    @app.exception_handler(db.AlreadyApplied)
    def known_problem(request, error):
        back = (urlparse(request.headers.get("referer", "")).path or "/") if request.method == "POST" else "/"
        return go(back, str(error))

    # --- resume and details ---

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        return page(request, "home", engines=engines.detect(), warning=engines.billing_warning(),
                    resume=db.get("resume"))

    @app.post("/resume")
    def upload(resume: UploadFile):
        content = resume.file.read(MAX_BYTES + 1)
        try:
            save_upload(resume.filename or "resume", content, engines.choose())
        except (ResumeError, engines.EngineError) as e:
            return go("/", str(e))
        return go("/details")

    @app.get("/details", response_class=HTMLResponse)
    def details(request: Request):
        if not db.get("profile"):
            return go("/", "Add your resume first.")
        return page(request, "details", p=db.get("profile"))

    @app.post("/details")
    async def save_details(request: Request):
        form, p = await request.form(), db.get("profile")
        for k in ("name", "email", "phone", "location", "linkedin", "github", "website", "education"):
            p[k] = form.get(k, "").strip() or None
        p["skills"] = split(form.get("skills", ""))
        p["is_student"] = {"yes": True, "no": False}.get(form.get("is_student"))
        year = form.get("graduation_year", "").strip()
        p["graduation_year"] = int(year) if year.isdigit() else None
        p["graduation_is_guess"] = False
        db.put("profile", p)
        db.put("profile_confirmed", True)
        return go("/want")

    @app.get("/want", response_class=HTMLResponse)
    def want(request: Request):
        if not db.get("profile_confirmed"):
            return go("/details" if db.get("profile") else "/")
        return want_page(request, db.get("want"))

    def want_page(request, w, error=""):
        p = db.get("profile")
        first = {**pipeline.DEFAULT_WANT, "roles": p.get("suggested_roles") or [],
                 "kinds": ["internship"] if p.get("is_student") else ["job"]}
        return page(request, "want", w=w or first, countries=COUNTRIES, error=error)

    @app.post("/want")
    async def save_want(request: Request):
        f = await request.form()
        starts, ends = f.getlist("from"), f.getlist("to")
        raw = {"kinds": f.getlist("kinds"), "mode": f.get("mode", "either"), "country": f.get("country", ""),
               "city": f.get("city", "").strip(), "count": f.get("count") or 20, "roles": split(f.get("roles", "")),
               "unavailable": [[a, b] for a, b in zip(starts, ends) if a or b], "min_pay": f.get("min_pay") or 0,
               "min_pay_currency": f.get("min_pay_currency", ""), "min_pay_period": f.get("min_pay_period", "month"),
               "avoid": split(f.get("avoid", "")), "linkedin": bool(f.get("linkedin")), "goal": f.get("goal", "list")}
        try:
            db.put("want", pipeline.clean_want(raw))
        except pipeline.WantError as e:
            return want_page(request, {**pipeline.DEFAULT_WANT, **raw}, str(e))
        engine = engines.choose()
        if not task.start("find", lambda say, stopped: pipeline.find(say, stopped, engine), "/results"):
            return go("/progress", "Something is already running.")
        return go("/progress")

    # --- progress ---

    @app.get("/progress", response_class=HTMLResponse)
    def progress(request: Request):
        return page(request, "progress")

    @app.get("/api/progress")
    def progress_data():
        return JSONResponse({"lines": task.lines[-200:], "running": task.running, "next": task.next})

    @app.post("/stop")
    def stop():
        task.stop()
        return go("/progress")

    # --- results ---

    @app.get("/results", response_class=HTMLResponse)
    def results(request: Request):
        r = db.get("results")
        if not r:
            return go("/")
        status = {a["job_key"]: a for a in db.applications()}
        return page(request, "results", r=r, status=status, how={j["key"]: classify(j) for j in r["jobs"]},
                    labels=LABELS, blocking=db.BLOCKING, auto=db.get("auto", {"on": False, "limit": 10}), goal=(db.get("want") or {}).get("goal"))

    @app.get("/results.csv")
    def csv_file():
        return Response("\ufeff" + share.results_csv(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": "attachment; filename=results.csv"})

    @app.get("/applications", response_class=HTMLResponse)
    def applications(request: Request):
        return page(request, "applications", rows=db.applications())

    # --- applying ---

    @app.get("/apply/{key}", response_class=HTMLResponse)
    def apply_page(request: Request, key: str):
        job = find_job(key)
        return page(request, "apply", job=job, plan=classify(job), labels=LABELS, form=forms_open.get(key),
                    note=db.get(f"note:{key}"), done=db.application(key), blocking=db.BLOCKING)

    @app.post("/apply/{key}/note")
    def note(key: str):
        write_note(find_job(key), engines.choose())
        return go(f"/apply/{key}")

    @app.post("/apply/{key}/draft")
    async def draft(request: Request, key: str):
        f, job = await request.form(), find_job(key)
        save_note(job, f.get("subject", ""), f.get("note", ""))
        if f.get("save_only"):
            return go(f"/apply/{key}", "Saved.")
        to = classify(job)["email"]
        if not to:
            raise ApplyError("This posting has no email address.")
        path = make_draft(job, to, db.get(f"note:{key}"))
        return Response(path.read_bytes(), media_type="message/rfc822",
                        headers={"Content-Disposition": f'attachment; filename="{path.name}"'})

    @app.post("/apply/{key}/open")
    def open_page(key: str):
        window_free()
        job = find_job(key)
        plan = classify(job)
        if plan["type"] == "manual":
            raise ApplyError(plan["why"])
        browser.open(plan["link"])
        forms_open[key] = browser.read(job, engines.choose(), wait=8)
        return go(f"/apply/{key}")

    @app.post("/apply/{key}/read")
    def read_page(key: str):
        window_free()
        forms_open[key] = browser.read(find_job(key), engines.choose())
        return go(f"/apply/{key}")

    @app.post("/apply/{key}/form")
    async def review(request: Request, key: str):
        """The user's reviewed answers. 'send' is only ever set by the button they click."""
        f, job, form = await request.form(), find_job(key), forms_open.get(key)
        if not form:
            raise ApplyError("Open the application page first.")
        for field in form["fields"]:
            if field["kind"] == "file":
                continue
            values = [v for v in f.getlist(field["id"]) if v.strip()]
            value = (values if field["kind"] == "multi" else values[0]) if values else None
            if value != field["answer"]:
                field.update(answer=value, source="You", needs_you=False)
                if value and field["label"]:
                    db.save_answer(field["label"], "\n".join(value) if isinstance(value, list) else value)
        form["fingerprint"] = fingerprint(form["fields"])
        return await run(request, act_on_form, key, job, form, bool(f.get("send")))

    def act_on_form(key, job, form, send):
        window_free()
        if send:
            if not form.get("can_submit"):
                raise ApplyError("Press Submit yourself in the browser window for this one.")
            done = browser.send(job, form["fields"])
            return go(f"/apply/{key}", f"{done['status']}. {done['detail']}")
        problems = browser.fill(form["fields"])
        return go(f"/apply/{key}", " ".join(problems) or "Filled in and checked. Look at the browser window.")

    async def run(_, action, *args):
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(action, *args)

    @app.post("/apply/{key}/pressed")
    def pressed(key: str):
        job, proof = find_job(key), browser.proof()
        if proof:
            db.set_application(job, db.SUBMITTED, f"The site said: \"{proof}\"")
            return go(f"/apply/{key}", "Submitted. The site confirmed it.")
        db.set_application(job, db.NOT_CONFIRMED, "You pressed Submit, but the page doesn't clearly confirm it.")
        return go(f"/apply/{key}", "The page doesn't clearly confirm it. Check your email for a confirmation.")

    @app.post("/apply/{key}/status")
    async def set_status(request: Request, key: str):
        choice, job = (await request.form()).get("status"), find_job(key)
        if choice == "clear":
            db.clear_application(key)
            return go(f"/apply/{key}", "Cleared. You can apply again.")
        if choice in (db.SENT, db.SUBMITTED):
            db.set_application(job, choice, "You told us this.")
            tip = " If an email bounces back, the address was wrong and it wasn't delivered." if choice == db.SENT else ""
            return go(f"/apply/{key}", f"Recorded.{tip}")
        return go(f"/apply/{key}")

    @app.post("/auto")
    def automatic():
        auto = db.get("auto", {"on": False, "limit": 10})
        if not auto["on"]:
            return go("/settings", "Turn on automatic sending first.")
        engine = engines.choose()
        if not engine:
            raise ApplyError("Applying needs Claude Code or Codex.")
        jobs = (db.get("results") or {}).get("jobs", [])
        task.start("apply", lambda say, stopped: apply_automatically(browser, jobs, engine, say, stopped, auto["limit"]),
                   "/applications")
        return go("/progress")

    # --- saved answers, tools, settings ---

    @app.get("/answers", response_class=HTMLResponse)
    def answers(request: Request):
        return page(request, "answers", rows=db.answers())

    @app.post("/answers")
    async def save_answers(request: Request):
        f = await request.form()
        if f.get("delete"):
            db.delete_answer(f["delete"])
        elif f.get("question", "").strip() and f.get("answer", "").strip():
            db.save_answer(f["question"].strip(), f["answer"].strip())
        return go("/answers")

    @app.get("/tools", response_class=HTMLResponse)
    def tools_page(request: Request):
        rows = tools.listing()
        return page(request, "tools", rows=rows, free=tools.free_mb() / 1024,
                    total=sum(r["size_installed_mb"] for r in rows) / 1024,
                    commands={r["name"]: [" ".join(c) for c in tools.commands(r)] for r in rows})

    @app.post("/tools")
    async def change_tools(request: Request):
        f = await request.form()
        name, action = f.get("name", ""), f.get("action")
        names = [r["name"] for r in tools.listing() if not r["installed"]] if name == "*" else [name]

        def work(say, stopped):
            for n in names:
                if stopped():
                    say("Stopped.")
                    return
                try:
                    if action == "install":
                        say(f"Saved in {tools.install(n, say)}")
                    elif action == "skills":
                        added, skipped = tools.add_skills(n)
                        say(f"Added {len(added)} skills to Claude Code." +
                            (f" Kept your own: {', '.join(skipped)}." if skipped else ""))
                    elif action == "remove":
                        kept = tools.remove(n)
                        say(f"Removed {n}." + (f" Kept files you changed: {', '.join(kept)}" if kept else ""))
                except tools.ToolError as e:
                    say(str(e))
        if not task.start("tools", work, "/tools"):
            return go("/progress", "Something is already running.")
        return go("/progress")

    @app.get("/settings", response_class=HTMLResponse)
    def settings(request: Request):
        return page(request, "settings", engines=engines.detect(), chosen=db.get("engine") or "",
                    model=db.get("model") or "", auto=db.get("auto", {"on": False, "limit": 10}), folder=data_dir())

    @app.post("/settings")
    async def save_settings(request: Request):
        f = await request.form()
        db.put("engine", f.get("engine") if f.get("engine") in ("claude", "codex", "none") else "")
        name = f.get("model", "").strip()
        if name.startswith("-"):
            return go("/settings", "That isn't a model name.")
        db.put("model", name)
        limit = f.get("limit", "10")
        db.put("auto", {"on": bool(f.get("auto")), "limit": min(max(int(limit), 1), 50) if limit.isdigit() else 10})
        return go("/settings", "Saved.")

    @app.post("/wipe")
    def wipe():
        task.stop()
        if task.running:
            return go("/settings", "Something is still running. Wait a moment, then try again.")
        browser.do(browser._stop)
        forms_open.clear()
        db.wipe()
        return go("/", "All your data is deleted.")

    return app


def split(text):
    return [x.strip() for x in text.replace("\n", ",").split(",") if x.strip()]


def run(port=0, open_page=True):
    import uvicorn
    s = socket.socket()
    s.bind(("127.0.0.1", port))  # this computer only, never the network
    port, token = s.getsockname()[1], secrets.token_urlsafe(32)
    url = f"http://127.0.0.1:{port}/open?token={token}"
    print(f"\nJobPilot is running. If your browser doesn't open, use this link:\n\n  {url}\n\n"
          "Keep this window open. Press Ctrl+C to stop.\n", flush=True)
    if open_page:
        threading.Timer(1, webbrowser.open, [url]).start()
    uvicorn.Server(uvicorn.Config(create_app(token, port), log_level="warning")).run(sockets=[s])
