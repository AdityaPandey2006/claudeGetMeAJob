"""Read, fill in, check and submit a web form. Works on a Playwright page.

Greenhouse, Lever and Ashby need no special cases: their fields have proper labels, so the general reader handles
them, including when the form sits inside a frame.
"""
import re
import time
from pathlib import Path

FIND = r"""() => {
  const seen = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > 0; };
  const txt = e => (e?.innerText || e?.textContent || '').replace(/\s+/g, ' ').trim();
  const byIds = ids => (ids || '').split(/\s+/).map(i => txt(document.getElementById(i))).join(' ').trim();
  const own = e => byIds(e.getAttribute('aria-labelledby')) || txt(e.labels?.[0]) || e.getAttribute('aria-label') || '';
  const near = e => { // the closest text before the field
    for (let n = e, i = 0; n && i < 4 && n.tagName !== 'FORM'; n = n.parentElement, i++)
      for (let p = n.previousElementSibling; p; p = p.previousElementSibling)
        if (!p.querySelector('input,select,textarea') && txt(p) && txt(p).length < 400) return txt(p);
    return ''; };
  const group = e => { const g = e.closest('fieldset,[role=radiogroup],[role=group]');
    return g ? (txt(g.querySelector('legend')) || byIds(g.getAttribute('aria-labelledby')) || g.getAttribute('aria-label')
      || near(g)) : ''; };
  const out = [], groups = {}; let n = 0;
  for (const e of document.querySelectorAll('input,select,textarea')) {
    const type = (e.type || '').toLowerCase();
    if (['hidden', 'submit', 'button', 'reset', 'image', 'search', 'password'].includes(type) || e.disabled || e.readOnly && e.getAttribute('role') !== 'combobox') continue;
    const choice = type === 'radio' || type === 'checkbox';
    // Styled file and choice inputs are often invisible themselves. Other invisible fields are traps for bots: skip.
    if (type !== 'file' && !seen(e) && !(choice && [...(e.labels || [])].some(seen))) continue;
    if (e.name === 'g-recaptcha-response' || e.name === 'h-captcha-response') continue;
    const id = e.dataset.jp = e.dataset.jp || 'f' + Date.now().toString(36) + n++;
    const required = e.required || e.getAttribute('aria-required') === 'true';
    if (choice) {
      const same = e.name ? [...document.querySelectorAll(`input[type=${type}]`)].filter(x => x.name === e.name) : [e];
      if (type === 'radio' || same.length > 1) {
        const key = type + ':' + (e.name || id);
        const g = groups[key] ||= (out.push({id, kind: type === 'radio' ? 'radio' : 'multi', label: group(e) || near(same[0].closest('label') || same[0]), options: [], ids: [], required: false}), out.at(-1));
        g.options.push(own(e) || e.value); g.ids.push(id); g.required ||= required || /\*\s*$/.test(g.label);
        continue;
      }
      out.push({id, kind: 'checkbox', label: own(e) || near(e), options: ['Yes', 'No'], required}); continue;
    }
    const label = own(e) || near(e) || e.placeholder || e.name || '';
    let kind = e.tagName === 'SELECT' ? 'select' : e.tagName === 'TEXTAREA' ? 'textarea' : type === 'file' ? 'file'
      : e.getAttribute('role') === 'combobox' ? 'combobox' : ['email', 'tel', 'url', 'number', 'date'].includes(type) ? type : 'text';
    const f = {id, kind, label, required: required || /\*\s*$/.test(label), name: e.name || ''};
    if (kind === 'select') f.options = [...e.options].filter(o => o.value && !o.disabled).map(o => txt(o));
    if (e.maxLength > 0) f.max = e.maxLength;
    out.push(f);
  }
  return out;
}"""

CAPTCHA_FRAME = re.compile(r"recaptcha/(api2|enterprise)/(anchor|bframe)|hcaptcha\.com|challenges\.cloudflare\.com|"
                           r"arkoselabs|funcaptcha|geo\.captcha-delivery", re.I)
CAPTCHA_ELEMENT = ".g-recaptcha, .h-captcha, .cf-turnstile, [data-sitekey], #px-captcha"
HUMAN_CHECK = re.compile(r"verify (that )?you('| a)re (a )?human|confirm you('| a)re (a )?human|i'?m not a robot|"
                         r"checking (if the site connection|your browser)", re.I)
CONFIRMED = re.compile(r"thank(s| you)[^.!\n]{0,30} for (applying|your (application|submission))|"
                       r"application (has been |was |is )?(successfully )?(submitted|received|sent)\b|"
                       r"(we|we've|we have) (successfully )?received your application|"
                       r"successfully (submitted|applied)|you('ve| have) (successfully )?applied", re.I)
SUBMIT = re.compile(r"^\s*(submit|apply|send)( (my|your|this))?( application| now| form)?\s*$", re.I)
ERRORS = ("[aria-invalid=true], [role=alert], .error, .errors, .error-message, .field-error, .invalid-feedback, "
          "[class*=errorMessage], [class*=error-message]")


class FormError(Exception):
    pass


def frames(page):
    return [f for f in page.frames if not f.is_detached()]


def _try(action, default=None):
    """Frames can vanish mid-read. That's normal, not a failure."""
    from playwright.sync_api import Error
    try:
        return action()
    except Error:
        return default


def page_text(page):
    return "\n".join(_try(lambda f=f: f.locator("body").inner_text(timeout=2000), "") for f in frames(page))


def looks_like_application(fields):
    labels = " ".join(f["label"].lower() for f in fields)
    return len(fields) >= 2 and ("mail" in labels or any(f["kind"] == "file" for f in fields))


def find_form(page, wait=12):
    """(frame, fields) of the application form, or (None, []). Waits for the fields themselves."""
    deadline = time.time() + wait
    while True:
        best = (None, [])
        for f in frames(page):
            if CAPTCHA_FRAME.search(f.url):
                continue
            fields = _try(lambda f=f: f.evaluate(FIND), []) or []
            if looks_like_application(fields) and len(fields) > len(best[1]):
                best = (f, fields)
        if best[0]:
            page.wait_for_timeout(400)  # let late fields arrive, then read once more
            again = _try(lambda f=best[0]: f.evaluate(FIND), []) or []
            return best[0], again if len(again) >= len(best[1]) else best[1]
        if time.time() > deadline:
            return best
        page.wait_for_timeout(300)


def read_choices(frame, fields):
    """Open each custom dropdown to see its choices, so the user can review real options."""
    for f in fields:
        if f["kind"] != "combobox":
            continue
        e = frame.locator(f"[data-jp='{f['id']}']")
        if _try(lambda e=e: e.click(timeout=2000) or True):
            found = []
            for _ in range(4):
                frame.page.wait_for_timeout(120)
                found = _try(lambda: frame.locator("[role=option]:visible").all_inner_texts(), []) or []
                if found:
                    break
            found = [t.strip() for t in found if t.strip()]
            if 0 < len(found) <= 300:  # none means it searches as you type
                f["options"] = found
            _try(lambda e=e: e.press("Escape"))


def has_captcha(page):
    if any(CAPTCHA_FRAME.search(f.url) for f in frames(page)):
        return True
    if any(_try(lambda f=f: f.locator(CAPTCHA_ELEMENT).count(), 0) for f in frames(page)):
        return True
    return bool(HUMAN_CHECK.search(page_text(page)))


def needs_login(page):
    return any(_try(lambda f=f: f.locator("input[type=password]:visible").count(), 0) for f in frames(page))


def submit_button(frame):
    for loc in (frame.get_by_role("button", name=SUBMIT), frame.locator("button[type=submit]:visible, "
                                                                        "input[type=submit]:visible")):
        for i in range(loc.count()):
            b = loc.nth(i)
            name = (b.inner_text() or b.get_attribute("value") or "").strip()
            if b.is_visible() and not re.search(r"next|continue|save|search|subscribe|log ?in|sign", name, re.I):
                return b
    return None


def same(a, b):
    def n(x):
        return re.sub(r"\s+", " ", str(x or "").replace("\r", "")).strip().lower()
    return n(a) == n(b)


def fill(frame, fields, answers):
    """Fill in the answers, then read every value back. Returns a list of plain-word problems."""
    problems = []
    for f in fields:
        value = answers.get(f["id"])
        if value in (None, "", []):
            if f["required"]:
                problems.append(f"\"{f['label']}\" is required but has no answer.")
            continue
        try:
            if not fill_one(frame, f, value):
                problems.append(f"\"{f['label']}\" didn't keep the answer.")
        except Exception as e:  # Playwright raises many kinds, and all of them mean the same to the user
            problems.append(f"\"{f['label']}\" couldn't be filled in ({type(e).__name__}).")
    return problems


def fill_one(frame, f, value):
    e = frame.locator(f"[data-jp='{f['id']}']")
    kind = f["kind"]
    if kind == "file":
        e.set_input_files(value)
        frame.page.wait_for_timeout(500)
        name = Path(value).name
        attached = _try(lambda: e.evaluate("e => [...e.files].map(f => f.name)"), []) or []
        return name in attached or name in frame.locator("body").inner_text()  # some sites clear the input
    if kind == "select":
        e.select_option(label=value)
        return same(e.evaluate("e => e.options[e.selectedIndex]?.text"), value)
    if kind in ("radio", "multi"):
        wanted = value if isinstance(value, list) else [value]
        for option, box_id in zip(f["options"], f["ids"]):
            box = frame.locator(f"[data-jp='{box_id}']")
            should = any(same(option, w) for w in wanted)
            if box.is_checked() != should and (kind == "multi" or should):
                tick(frame, box, box_id)
        checked = [o for o, i in zip(f["options"], f["ids"]) if frame.locator(f"[data-jp='{i}']").is_checked()]
        return sorted(map(str.lower, checked)) == sorted(str(w).lower() for w in wanted)
    if kind == "checkbox":
        should = str(value).lower() in ("yes", "true", "on")
        if e.is_checked() != should:
            tick(frame, e, f["id"])
        return e.is_checked() == should
    if kind == "combobox":
        e.click()
        e.press_sequentially(str(value), delay=15)
        options = frame.locator("[role=option]:visible")
        options.first.wait_for(timeout=5000)
        frame.page.wait_for_timeout(300)
        texts = options.all_inner_texts()
        exact = [i for i, t in enumerate(texts) if same(t, value)]
        close = [i for i, t in enumerate(texts) if re.match(re.escape(str(value)) + r"\b", t.strip(), re.I)]
        close = close if len(close) == 1 else [i for i, t in enumerate(texts) if str(value).lower() in t.lower()]
        if not exact and len(close) != 1:
            e.press("Escape")
            return False  # several places share a name, so let the user pick
        options.nth((exact or close)[0]).click(timeout=5000)
        # The choice is shown beside the input, not in it. Look in the smallest box around it that has any text.
        shown = e.evaluate("""e => { if (e.value) return e.value; let n = e.closest('[class*=control]') || e.parentElement;
          for (let i = 0; n && i < 4 && !n.innerText.trim(); i++) n = n.parentElement; return n?.innerText || ''; }""")
        return bool(shown.strip()) and (same(shown, value) or str(value).lower() in shown.lower() or
                                        shown.strip().lower() in str(value).lower())
    e.fill(str(value))
    return same(e.input_value(), value) or (kind == "tel" and re.sub(r"\D", "", e.input_value())[-8:] ==
                                            re.sub(r"\D", "", str(value))[-8:])


def tick(frame, box, box_id):
    if box.is_visible():
        box.click()
    else:  # styled inputs: click the label people see
        box.evaluate("e => (e.labels?.[0] || e).click()")


def visible_errors(page):
    found = []
    for f in frames(page):
        loc = f.locator(ERRORS)
        for i in range(min(_try(loc.count, 0), 20)):
            text = _try(lambda i=i, loc=loc: loc.nth(i).inner_text(timeout=500) if loc.nth(i).is_visible() else "", "")
            if text and text.strip():
                found.append(re.sub(r"\s+", " ", text).strip()[:200])
        if _try(lambda f=f: f.locator("[aria-invalid=true]:visible").count(), 0) and not found:
            found.append("Some answers were not accepted.")
    return list(dict.fromkeys(found))


def confirmation(page, before=""):
    """The sentence that proves it went through, if it wasn't already on the page beforehand."""
    for m in CONFIRMED.finditer(page_text(page)):
        if m[0].lower() not in before.lower():
            return m[0]
    return None


def press_submit(page, frame, wait=25):
    """Press Submit once. Returns ('submitted' | 'error' | 'unknown', detail)."""
    button = submit_button(frame)
    if not button:
        raise FormError("There's no Submit button on this page. It may have more steps.")
    before, old_errors = page_text(page), visible_errors(page)
    button.click(timeout=8000)
    deadline = time.time() + wait
    while time.time() < deadline:
        _try(lambda: page.wait_for_timeout(400))
        errors = [e for e in visible_errors(page) if e not in old_errors]
        proof = confirmation(page, before)
        errors = [e for e in errors if not CONFIRMED.search(e)]
        if errors:  # checked first, so an error is never mistaken for success
            return "error", "; ".join(errors[:3])
        if proof:
            return "submitted", f"The site said: \"{proof}\""
    return "unknown", "The site didn't clearly say whether it arrived."
