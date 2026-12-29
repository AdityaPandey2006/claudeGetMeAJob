"""Rules decided by ordinary code, so no posting can talk its way past them."""
import re
from datetime import date, timedelta

CURRENCY = r"(?:₹|rs\.?|inr|\$|usd|€|eur|£|gbp)"
MONEY = rf"(?:{CURRENCY}\s*\d[\d,.]*|\d[\d,.]*\s*(?:{CURRENCY}|rupees|dollars|/-))"
FEE_WORD = (r"(?:registration|application|enrol?lment|training|security|refundable|processing|certificat\w+|programme?|"
            r"course|internship|onboarding|joining|admin\w*|placement|laptop)\s+(?:fees?|deposits?|charges?)")
FEE = re.compile(FEE_WORD, re.I)
FEE_DENIED_BEFORE = re.compile(r"\b(no|not|zero|without|never|free of|nor|don'?t|doesn'?t|any)\b[^.!?\n]{0,50}$", re.I)
FEE_DENIED_AFTER = re.compile(r"^\W*(?:is |are |will be )?(?:none|nil|zero|0\b|free|no\b|not |waived|covered|reimbursed|"
                              r"paid by (?:us|the company))", re.I)
PAY_TO_JOIN = re.compile(r"(?:candidates?|interns?|applicants?|you|students?)\s+(?:must|need to|have to|will need to|"
                         r"are required to|should)\s+(?:first\s+)?(?:pay|deposit)\b(?!\s+attention)", re.I)
INJECTION = re.compile(
    r"(?:ignore|disregard|forget|override)\b.{0,40}\b(?:previous|prior|above|earlier|all|your)\b.{0,30}"
    r"\b(?:instruction|prompt|rule|direction)|\bsystem prompt\b|\b(?:if you are|you are|as) an? (?:ai|llm|large language|"
    r"language model|automated)\b|\b(?:ai|llm)s? (?:agents?|assistants?|models?|tools?) (?:must|should|reading)\b|"
    r"\b(?:give|assign|rate|score)\b.{0,40}\b(?:score|candidate|job|posting|fit)\b.{0,30}\b(?:100|10/10|highest|perfect)",
    re.I)
OFFICE = re.compile(r"\b(?:work from office|wfo|on-?site only|in-?office only|not (?:a )?remote|no remote|"
                    r"no work from home|this is an on-?site|must work on-?site|work mode\s*:?\s*(?:on-?site|in-?office|office))\b",
                    re.I)
MONTHS = "january february march april may june july august september october november december".split()
PER_MONTH = {"hour": 160, "day": 21, "week": 4.33, "month": 1, "year": 1 / 12}


def without_injections(text):
    """Remove sentences aimed at AI tools. Returns (text, whether any were found)."""
    parts = re.split(r"(?<=[.!?\n])", text or "")
    kept = [p for p in parts if not INJECTION.search(p)]
    return "".join(kept), len(kept) != len(parts)


def fee(text):
    """'yes' if the posting clearly asks for money, 'maybe' if it only mentions a fee, else ''."""
    maybe = ""
    text = text or ""
    if m := PAY_TO_JOIN.search(text):
        if not re.search(r"\b(?:not|never|don'?t)\b", text[max(0, m.start() - 20):m.end()], re.I):
            return "yes"
    for m in FEE.finditer(text):
        before, after = text[max(0, m.start() - 60):m.start()], text[m.end():m.end() + 45]
        if FEE_DENIED_BEFORE.search(before) or FEE_DENIED_AFTER.search(after):
            continue
        if re.search(MONEY, after, re.I) or re.search(MONEY + r"[^.\n]{0,12}$", before, re.I):
            return "yes"
        maybe = "maybe"
    return maybe


def monthly(amount, period):
    return amount * PER_MONTH[period] if amount and period in PER_MONTH else None


def pay_text(salary):
    if not salary or not salary.get("min"):
        return "Not listed"
    low, high = salary["min"], salary.get("max")
    amount = f"{low:,.0f}" + (f" to {high:,.0f}" if high and high != low else "")
    return f"{salary.get('currency') or ''} {amount}" .strip() + (f" a {salary['period']}" if salary.get("period") else "")


def below_minimum(job, want):
    """Only when both are in the same currency. Otherwise we can't honestly compare."""
    s = job.get("salary") or {}
    if not want["min_pay"] or (s.get("currency") or "").upper() != want["min_pay_currency"].upper():
        return False
    best = monthly(s.get("max") or s.get("min"), s.get("period"))
    return best is not None and best < monthly(want["min_pay"], want["min_pay_period"])


# --- dates -----------------------------------------------------------------

def find_duration(text):
    """Months stated in the text, or None. Ignores '6 months of experience'."""
    text = text or ""
    patterns = (r"(?:duration|tenure|internship period|contract length|length)\W{0,6}(?:\w+\W+){0,3}?(\d{1,2})(?:\s*(?:-|–|to)\s*\d{1,2})?\s*\+?\s*(month|week)",
                r"(\d{1,2})(?:\s*(?:-|–|to)\s*\d{1,2})?[\s-]*(month|week)s?(?:'s?)?[\s-]+(?:\w+[\s-]+){0,2}?(?:internship|contract|program|duration|paid|unpaid|remote)")
    for p in patterns:
        if m := re.search(p, text, re.I):
            n = int(m[1])
            return n if m[2].lower() == "month" else round(n / 4.33, 1)
    return None


def find_start(text, today=None):
    today = today or date.today()
    m = re.search(r"start(?:ing|s)?(?: date)?\W{0,4}(?:on |from |in |by )?(.{0,30})", text or "", re.I)
    if not m:
        return None
    if re.search(r"immediate|asap|as soon as", m[1], re.I):
        return today
    d = re.search(r"(?:(\d{1,2})(?:st|nd|rd|th)?\s+)?(" + "|".join(x[:3] for x in MONTHS) +
                  r")[a-z]*\.?\s*(?:(\d{1,2})(?:st|nd|rd|th)?(?!\d),?\s*)?(20\d\d)", m[1], re.I)
    if not d:
        return None
    month = [x[:3] for x in MONTHS].index(d[2].lower()) + 1
    try:
        return date(int(d[4]), month, int(d[1] or d[3] or 1))
    except ValueError:
        return None


def _parse(d):
    try:
        return date.fromisoformat(d) if isinstance(d, str) else d
    except ValueError:
        return None


def check_dates(duration, start, unavailable, kind="internship", today=None):
    """('fits' | 'clashes' | 'unclear', explanation) for the user's unavailable dates."""
    today = today or date.today()
    ranges = [(a, b) for s, e in unavailable or [] if (a := _parse(s)) and (b := _parse(e)) and b >= today]
    if not ranges:
        return "fits", ""
    if kind == "job":
        return "unclear", "A permanent job would run through the dates you're not available. Ask first."
    if not duration:
        return "unclear", "The posting doesn't say how long it lasts. Ask first."
    length = timedelta(days=round(duration * 30.4))

    def clashes(begin):
        # A few days of overlap can come from rounding months, so allow a week.
        return any(begin <= b and begin + length - timedelta(days=7) >= a for a, b in ranges)
    lasts = f"{duration:g} month{'' if duration == 1 else 's'}"
    if begin := _parse(start):
        begin = max(begin, today)
        if clashes(begin):
            return "clashes", f"{lasts} from {begin.day} {begin:%b %Y} overlaps dates you're not available."
        return "fits", ""
    # No start date given: most start within two months. If none of those work, it clashes.
    if all(clashes(today + timedelta(days=d)) for d in range(7, 61, 7)):
        return "clashes", f"{lasts} starting in the next two months overlaps dates you're not available."
    return "unclear", f"It lasts {lasts} but gives no start date. Ask first."


# --- the cheap filter --------------------------------------------------------

SENIOR = re.compile(r"\b(senior|sr\.?|staff|principal|lead|head|director|manager|vp|architect)\b", re.I)


def quick_filter(job, want, today=None):
    """Checks that need no AI. Returns (reason to leave it out or None, warnings)."""
    today = today or date.today()
    text, warnings = job["description"], []
    if job["closed"]:
        return "Closed", warnings
    if job["deadline"] and job["deadline"] < today.isoformat():
        return "The deadline has passed", warnings
    name = job["company"].lower()
    if any(a.strip().lower() in name for a in want["avoid"] if a.strip()):
        return "You asked to avoid this company", warnings
    if below_minimum(job, want):
        return f"Pays less than your minimum ({pay_text(job['salary'])})", warnings
    asks = fee(text)
    if asks == "yes":
        return "Asks for a fee or deposit. Real employers don't charge you to work", warnings
    if asks:
        warnings.append("Mentions a fee. Check who pays it, and don't pay one yourself.")
    if want["mode"] == "remote" and (job["work_mode"] in ("onsite", "hybrid") or OFFICE.search(text)):
        return "Not really remote", warnings
    if want["mode"] == "onsite" and job["work_mode"] == "remote":
        return "Remote, but you asked for on-site", warnings
    if job["kind"] and job["kind"] not in want["kinds"]:
        return f"It's {'an internship' if job['kind'] == 'internship' else 'a regular job'}", warnings
    if want["kinds"] == ["internship"] and SENIOR.search(job["title"]) and "intern" not in job["title"].lower():
        return "Not an internship", warnings
    if without_injections(text)[1]:
        warnings.append("This posting contains text aimed at AI tools. It was ignored.")
    if re.search(r"\bunpaid\b|stipend\s*:?\s*(?:none|nil|no\b)|no stipend", text, re.I):
        warnings.append("Unpaid.")
    elif not job["salary"]:
        warnings.append("Pay not listed.")
    if len(text) < 200:
        warnings.append("Very little detail in the posting. Read the original before applying.")
    return None, warnings


def words(text):
    return set(re.findall(r"[a-z][a-z+#.]*[a-z+#]|[cr]\b", (text or "").lower()))


def basic_fit(job, profile, roles):
    """Simple keyword score, 0 to 100. Used to order postings, and as the score when there's no AI."""
    title = words(job["title"])
    role = max((len(words(r) & title) / max(len(words(r)), 1) for r in roles), default=0)
    text = f" {job['title']} {job['description']} ".lower()
    hits = [s for s in profile.get("skills") or []
            if re.search(rf"(?<![\w+#]){re.escape(s.lower())}(?![\w+#])", text)]
    return round(45 * role + 55 * min(len(hits), 5) / 5), hits
