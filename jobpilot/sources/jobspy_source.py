"""Indeed, Naukri and (only if switched on) LinkedIn, through the JobSpy library."""
import re

from . import Blocked, SourceError, clean, is_block, make_job

HOSTS = {"indeed": ["apis.indeed.com"], "naukri": ["www.naukri.com"], "linkedin": ["www.linkedin.com"]}
LABELS = {"indeed": "Indeed", "naukri": "Naukri", "linkedin": "LinkedIn"}
STEP = 25
MAX_RESULTS = {"indeed": 200, "naukri": 100, "linkedin": 25}  # LinkedIn blocks quickly, so one small page

COUNTRIES = {
    "ar": "argentina", "au": "australia", "at": "austria", "be": "belgium", "br": "brazil", "ca": "canada",
    "cl": "chile", "cn": "china", "co": "colombia", "cz": "czech republic", "dk": "denmark", "eg": "egypt",
    "fi": "finland", "fr": "france", "de": "germany", "gr": "greece", "hk": "hong kong", "hu": "hungary",
    "in": "india", "id": "indonesia", "ie": "ireland", "il": "israel", "it": "italy", "jp": "japan",
    "my": "malaysia", "mx": "mexico", "nl": "netherlands", "nz": "new zealand", "ng": "nigeria", "no": "norway",
    "pk": "pakistan", "ph": "philippines", "pl": "poland", "pt": "portugal", "qa": "qatar", "ro": "romania",
    "sa": "saudi arabia", "sg": "singapore", "za": "south africa", "kr": "south korea", "es": "spain",
    "se": "sweden", "ch": "switzerland", "tw": "taiwan", "th": "thailand", "tr": "türkiye", "ua": "ukraine",
    "ae": "united arab emirates", "gb": "uk", "us": "usa", "vn": "vietnam"}


def scrape(**kwargs):
    from jobspy import scrape_jobs  # slow to import, so only when needed
    return scrape_jobs(**kwargs).to_dict("records")


def present(value):
    return value if value is not None and value == value and value != "" else None  # noqa: PLR0124 (NaN != NaN)


class JobSpySource:
    def __init__(self, site):
        self.site = self.name = site
        self.label, self.hosts = LABELS[site], HOSTS[site]

    def pages(self, want, role, kind):
        if self.site == "naukri" and want["country"] not in ("in", ""):
            return
        if self.site != "linkedin" and want["country"] and want["country"] not in COUNTRIES:
            return
        country = COUNTRIES.get(want["country"], "")
        if self.site == "indeed" and not country:
            return  # Indeed searches one country at a time
        for offset in range(0, MAX_RESULTS[self.site], STEP):
            try:
                rows = scrape(
                    site_name=[self.site], search_term=f"{role} intern" if kind == "internship" else role,
                    location=want["city"] or country, country_indeed=country or "usa",
                    is_remote=want["mode"] == "remote", results_wanted=STEP, offset=offset,
                    fetch_description=self.site == "naukri", verbose=0)
            except Exception as e:
                if "429" in str(e):
                    raise SourceError(f"{self.label} asked us to slow down, so we stopped searching it.") from e
                if is_block(e):
                    raise Blocked(f"{self.label} is blocked by the network.") from e
                raise SourceError(f"{self.label} stopped responding.") from e
            yield [self.convert(r, kind, want) for r in rows]
            if len(rows) < STEP // 2:
                return

    def convert(self, r, kind, want):
        r = {k: present(v) for k, v in r.items()}
        salary = None
        if r.get("min_amount"):
            period = {"monthly": "month", "yearly": "year", "hourly": "hour", "weekly": "week", "daily": "day"}
            salary = {"min": r["min_amount"], "max": r.get("max_amount"), "currency": r.get("currency"),
                      "period": period.get(str(r.get("interval")), r.get("interval"))}
        types = str(r.get("job_type") or "")
        emails = r.get("emails") or []
        return make_job(
            source=self.site, board=self.site, title=clean(r["title"]), company=clean(r.get("company")),
            url=r["job_url"], apply_link=r.get("job_url_direct"), location=str(r.get("location") or ""),
            countries=[want["country"]] if want["country"] else [],
            # LinkedIn ignores the remote filter, so its label means nothing.
            work_mode="remote" if r.get("is_remote") and self.site != "linkedin" else None,
            # Labels are often wrong. If the title says intern, let the full text decide later.
            kind="internship" if "intern" in types or re.search(r"\bintern", r["title"], re.I) else ("job" if types else kind),
            posted=str(r["date_posted"])[:10] if r.get("date_posted") else None, salary=salary,
            emails=emails if isinstance(emails, list) else re.split(r"[,\s]+", emails),
            description=clean(r.get("description")))
