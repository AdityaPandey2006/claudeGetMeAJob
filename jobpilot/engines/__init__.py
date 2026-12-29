"""The user's own Claude Code or Codex. It reads text and returns JSON; it never gets tools."""
import json
import os
import re
import subprocess
import tempfile

import jsonschema

from .. import db


class EngineError(Exception):
    pass


class UsageLimit(EngineError):
    pass


LIMIT = re.compile(r"(usage|rate|session|weekly|5-hour|spend\w*)[ -]limit|limit (reached|exceeded)|hit your .{0,20}limit|"
                   r"too many requests|\b429\b|out of (credits|usage)|quota", re.I)


class AIEngine:
    """name, label, installed(), signed_in() and _run(prompt, schema) -> object."""
    name = label = install_help = ""

    def installed(self) -> bool:
        raise NotImplementedError

    def signed_in(self) -> bool:
        raise NotImplementedError

    def _run(self, prompt: str, schema: dict):
        raise NotImplementedError

    def ask(self, prompt: str, schema: dict):
        """Ask, then check the reply against the schema ourselves. One retry for a malformed reply."""
        for attempt in (1, 2):
            try:
                reply = self._run(prompt, schema)
                jsonschema.validate(reply, schema)
                return reply
            except UsageLimit:
                raise
            except (jsonschema.ValidationError, json.JSONDecodeError) as e:
                if attempt == 2:
                    raise EngineError(f"{self.label} sent back an answer in the wrong format.") from e


def run_command(args, prompt, cwd, timeout=300):
    """No shell, ever: the prompt holds resume and job text and goes in on standard input."""
    try:
        return subprocess.run(args, input=prompt, cwd=cwd, timeout=timeout, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired as e:
        raise EngineError("The AI took too long to answer.") from e
    except OSError as e:
        raise EngineError(f"Couldn't start the AI command: {e}") from e


def fail(label, text):
    text = (text or "").strip()[-400:]
    if LIMIT.search(text):
        raise UsageLimit(f"{label} says you've reached a usage limit. {text}")
    raise EngineError(f"{label} couldn't answer. {text}")


def empty_dir():
    return tempfile.TemporaryDirectory(prefix="jobpilot-")


def all_engines():
    from .claude import Claude
    from .codex import Codex
    return [Claude(), Codex()]


def detect():
    """What's installed and signed in, for the start page and `jobpilot check`."""
    found = []
    for e in all_engines():
        there = e.installed()
        found.append({"name": e.name, "label": e.label, "installed": there,
                      "signed_in": there and e.signed_in(), "help": e.install_help})
    return found


def choose():
    """The engine to use, or None for basic matching."""
    if os.environ.get("JOBPILOT_NO_AI"):
        return None
    wanted = db.get("engine")
    if wanted == "none":
        return None
    ready = [e for e in all_engines() if e.installed() and e.signed_in()]
    return next((e for e in ready if e.name == wanted), ready[0] if ready else None)


def billing_warning():
    keys = [k for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY") if os.environ.get(k)]
    if keys:
        return f"{' and '.join(keys)} is set on this computer, so AI use may be billed to that key instead of your plan."
    return ""


def model():
    return db.get("model") or None
