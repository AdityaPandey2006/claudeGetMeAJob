"""freehire.me's public API. Free without a key for personal, non-commercial use."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from . import USER_AGENT, Blocked, SourceError, clean, is_block, make_job

API = "https://freehire.me/api/v1"
PAGE = 50


def get(path, params=None):
    url = f"{API}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}),
                                        timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if is_block(e):
                raise Blocked("freehire.me is blocked by the network.") from e
            if e.code in (429, 503) and attempt < 2:
                wait = e.headers.get("Retry-After", "")
                time.sleep(min(int(wait) if wait.isdigit() else 5, 60))
                continue
            raise SourceError(f"freehire.me returned an error ({e.code}).") from e
        except (OSError, ValueError) as e:
            if is_block(e):
                raise Blocked("freehire.me is blocked by the network.") from e
            if attempt == 2:
                raise SourceError("freehire.me didn't respond.") from e
            time.sleep(1)


class Freehire:
    name, label, hosts = "freehire", "freehire.me", ["freehire.me"]

    def pages(self, want, role, kind):
        params = {"q": role, "q_fields": "title", "sort": "posted_at", "limit": PAGE, "description_format": "text"}
        if want["mode"] == "remote":
            params["work_mode"] = "remote"
        elif want["mode"] == "onsite":
            params["work_mode"] = "onsite,hybrid"
        if want["country"]:
            params["countries"] = want["country"]
        if kind == "internship":
            params["seniority"] = "intern"  # finds far more than employment_type=internship
        else:
            params["seniority_exclude"] = "intern"
        for offset in range(0, 10000 - PAGE, PAGE):
            # The agent endpoint returns whole descriptions; the normal one cuts them short.
            reply = get("/agent/jobs/search", {**params, "offset": offset})
            ignored = [p["param"] for p in reply["meta"].get("ignored_params") or []]
            if ignored:
                raise SourceError(f"freehire.me no longer understands these filters: {', '.join(ignored)}.")
            yield [self.convert(j, kind) for j in reply["data"]]
            if offset + PAGE >= reply["meta"]["total"]:
                return

    @staticmethod
    def convert(j, kind):
        extra = j.get("enrichment") or {}
        page = f"https://freehire.me/jobs/{j['public_slug']}"
        salary = j.get("salary")
        if not salary and extra.get("salary_min"):
            salary = {"min": extra["salary_min"], "max": extra.get("salary_max"),
                      "currency": extra.get("salary_currency"), "period": extra.get("salary_period")}
        # apply_url is their /go/ redirect, which robots.txt closes to automation. People click it from `page`.
        return make_job(
            source="freehire", board=j.get("source") or "", slug=j["public_slug"], title=clean(j["title"]),
            company=clean(j.get("company")), url=page, location=clean(j.get("location")),
            countries=j.get("countries") or [], work_mode=j.get("work_mode"),
            kind="internship" if {"intern", "internship"} & {j.get("employment_type"), j.get("experience_level"),
                                                             extra.get("employment_type"), extra.get("seniority")}
            else kind,
            posted=(j.get("posted_at") or "")[:10] or None, closed=bool(j.get("closed_at")),
            deadline=(j.get("application_deadline") or "")[:10] or None, salary=salary,
            description=clean(j.get("description")))
