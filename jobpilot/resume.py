"""Read a PDF or DOCX resume and turn it into a profile the user can correct."""
import io
import json
import re
import zipfile
from datetime import date

from . import db
from .paths import PROMPTS, data_dir

MAX_BYTES = 5 * 1024 * 1024
PROFILE_FIELDS = ("name", "email", "phone", "location", "linkedin", "github", "website", "education")


class ResumeError(Exception):
    """A message that can be shown to the user as it is."""


def nullable(t):
    return {"type": [t, "null"]}


def obj(props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


STRINGS = {"type": "array", "items": {"type": "string"}}
PROFILE_SCHEMA = obj({
    **{f: nullable("string") for f in PROFILE_FIELDS},
    "skills": STRINGS, "suggested_roles": STRINGS,
    "is_student": nullable("boolean"), "graduation_year": nullable("integer"),
    "graduation_is_guess": {"type": "boolean"},
})

SKILLS = """python java javascript typescript react angular vue node.js express django flask fastapi spring c++ c# .net go
rust kotlin swift php ruby sql mysql postgresql mongodb redis aws azure gcp docker kubernetes linux git terraform pytorch
tensorflow pandas numpy scikit-learn html css figma photoshop illustrator excel tableau power bi selenium matlab r
salesforce sap seo accounting tally marketing sales copywriting recruiting autocad solidworks""".replace("\n", " ")
SKILL_LIST = sorted(set(SKILLS.replace("power bi", "power_bi").split()))


def read_text(name, content):
    if len(content) > MAX_BYTES:
        raise ResumeError("That file is over 5 MB. Please upload a smaller one.")
    if content[:5] == b"%PDF-":
        text = _pdf(content)
    elif content[:4] == b"PK\x03\x04" and name.lower().endswith(".docx"):
        text = _docx(content)
    else:
        raise ResumeError("Please upload a PDF or Word (.docx) file.")
    text = re.sub(r"[ \t\xa0]+", " ", text).replace("\x00", "")
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    if len(re.findall(r"\w{2,}", text)) < 20:
        raise ResumeError("This file has no readable text. It may be a scan or a picture. "
                          "Please export your resume again as a normal PDF or Word file.")
    return text[:40000]


def _pdf(content):
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(content))
        if len(reader.pages) > 20:
            raise ResumeError("That PDF has more than 20 pages, so it doesn't look like a resume.")
        text, links = [], []
        for page in reader.pages:
            text.append(page.extract_text() or "")
            for a in page.get("/Annots") or []:
                uri = (a.get_object().get("/A") or {}).get("/URI")
                if uri:
                    links.append(str(uri))
        return "\n".join(text + sorted(set(links)))
    except ResumeError:
        raise
    except Exception as e:
        raise ResumeError("This PDF couldn't be opened. It may be damaged or password protected.") from e


def _docx(content):
    from docx import Document
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            if sum(i.file_size for i in z.infolist()) > 60 * 1024 * 1024:
                raise ResumeError("That Word file is too large to open safely.")
        doc = Document(io.BytesIO(content))
        parts = [p.text for p in doc.paragraphs]
        parts += [" | ".join(c.text for c in row.cells) for t in doc.tables for row in t.rows]
        parts += [r.target_ref for r in doc.part.rels.values() if r.is_external]
        return "\n".join(parts)
    except ResumeError:
        raise
    except Exception as e:
        raise ResumeError("This Word file couldn't be opened. It may be damaged.") from e


def basic_profile(text):
    """What can be read without AI. The user corrects the rest."""
    def first(pattern):
        m = re.search(pattern, text, re.I)
        return m.group(0).strip().rstrip(".,;)") if m else None
    low = text.lower()
    skills = [s.replace("_", " ") for s in SKILL_LIST
              if re.search(rf"(?<![\w+#.]){re.escape(s.replace('_', ' '))}(?![\w+#])", low)]
    skills = [s for s in skills if s not in ("r", "go") or re.search(rf"[,|:]\s*{s}\s*[,|\n]", low)]
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    name = lines[0] if lines and re.fullmatch(r"[^\W\d_][\w .'-]{2,50}", lines[0]) else None
    return {"name": name, "email": first(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
            "phone": first(r"(?<![\w/])\+?\d[\d ()-]{8,16}\d(?!\w)"), "location": None,
            "linkedin": first(r"(https?://)?(www\.)?linkedin\.com/in/[\w%-]+"),
            "github": first(r"(https?://)?(www\.)?github\.com/[\w-]+"), "website": None, "education": None,
            "skills": skills, "suggested_roles": [], "is_student": None, "graduation_year": None,
            "graduation_is_guess": True}


def fill_prompt(name, data):
    template = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    # Data goes in last, so braces or placeholders inside it are never expanded.
    return template.replace("{today}", date.today().isoformat()).replace(
        "{data}", json.dumps(data, ensure_ascii=False, indent=1))


def build_profile(text, engine):
    if not engine:
        return basic_profile(text)
    return engine.ask(fill_prompt("profile", {"resume": text}), PROFILE_SCHEMA)


def save_upload(name, content, engine):
    """Read, build and store. Returns the profile. The old resume is kept if anything fails."""
    text = read_text(name, content)
    profile = build_profile(text, engine)
    folder = data_dir() / "resume"
    folder.mkdir(exist_ok=True)
    for old in folder.iterdir():
        old.unlink()
    safe = re.sub(r"[^\w. -]", "_", re.split(r"[\\/]", name)[-1])[-80:]
    (folder / safe).write_bytes(content)
    db.put("resume", {"file": safe, "text": text})
    db.put("profile", profile)
    db.put("profile_confirmed", False)
    return profile


def resume_path():
    r = db.get("resume")
    p = data_dir() / "resume" / r["file"] if r else None
    return p if p and p.exists() else None


def quoted(phrases, *sources):
    """Keep only phrases that really appear in the sources."""
    flat = " ".join(re.sub(r"\W+", " ", s or "").lower() for s in sources)
    return [p for p in phrases if (n := re.sub(r"\W+", " ", p).lower().strip()) and len(n) > 1 and n in flat]
