"""Job sources. Each has name, label, hosts, and pages(want, role, kind) yielding lists of jobs."""
import hashlib
import html
import re
import urllib.error
import urllib.request

from .. import __version__

USER_AGENT = f"jobpilot/{__version__}"


class SourceError(Exception):
    """A source stopped working. The message can be shown to the user."""


class Blocked(SourceError):
    """The network refused to let us reach the site. This is not the same as 'no jobs found'."""


def clean(text):
    # Some postings are escaped twice. Keep line breaks: they carry meaning.
    text = html.unescape(html.unescape(text or ""))
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?i)<(br|/p|/li|/h\d|/div|/tr)[^>]*>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\\([-_*.+!#&()])", r"\1", text).replace("**", "")
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def _norm(text):
    return re.sub(r"\W+", " ", (text or "").lower()).strip()


def company_key(name):
    return re.sub(r"\b(pvt|private|ltd|limited|inc|llc|llp|corp|co|gmbh|technologies|solutions)\b", "",
                  _norm(name)).replace(" ", "")


def job_key(title, company, url=""):
    """The same job from two sources gets the same key. With no company name, use the link."""
    who = company_key(company) or url
    return hashlib.sha256(f"{_norm(title)}|{who}".encode()).hexdigest()[:16]


def make_job(**f):
    f["key"] = job_key(f["title"], f["company"], f["url"])
    return {"kind": None, "work_mode": None, "location": "", "countries": [], "posted": None, "deadline": None,
            "closed": False, "salary": None, "apply_link": None, "emails": [], "description": "", **f}


def is_block(error):
    """Tell 'the network won't let us' apart from an ordinary website error."""
    headers = getattr(error, "headers", None)
    if headers and "host_not_allowed" in str(headers.get("x-deny-reason", "")):
        return True
    return bool(re.search(r"tunnel|proxy|host_not_allowed|not known|ENOTFOUND|name resolution|getaddrinfo|"
                          r"could not resolve|CONNECT", str(error), re.I))


def all_sources(linkedin=False):
    from .freehire import Freehire
    from .jobspy_source import JobSpySource
    out = [Freehire(), JobSpySource("indeed"), JobSpySource("naukri")]
    return out + [JobSpySource("linkedin")] if linkedin else out


def check_host(host):
    """'ok', 'blocked' or 'down'."""
    request = urllib.request.Request(f"https://{host}/", headers={"User-Agent": USER_AGENT}, method="HEAD")
    try:
        urllib.request.urlopen(request, timeout=12).close()
        return "ok"
    except urllib.error.HTTPError as e:
        return "blocked" if is_block(e) else "ok"  # any other reply means we reached the site
    except OSError as e:
        return "blocked" if is_block(e) else "down"


def check_sources(linkedin=False):
    from concurrent.futures import ThreadPoolExecutor
    sources = all_sources(linkedin)
    with ThreadPoolExecutor(4) as pool:
        states = list(pool.map(lambda s: check_host(s.hosts[0]), sources))
    return [{"name": s.name, "label": s.label, "host": s.hosts[0], "state": state}
            for s, state in zip(sources, states)]


def blocked_help(hosts, cloud):
    names = "\n".join(f"  {h}" for h in hosts)
    if cloud:
        return ("These sites are blocked by your cloud environment's network settings:\n" + names +
                "\nTo fix it: open the environment's settings on claude.ai/code, choose Network access > Limited, add "
                "the sites above to Allowed domains (one per line), keep \"Allow package managers\" ticked, and save. "
                "Then start a new session.")
    return "These sites can't be reached from this computer:\n" + names + \
        "\nCheck your internet connection, VPN or firewall, then try again."
