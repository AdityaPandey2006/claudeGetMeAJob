import json
import shutil
import subprocess

from ..paths import in_cloud
from . import AIEngine, empty_dir, fail, model, run_command


class Claude(AIEngine):
    name, label = "claude", "Claude Code"
    install_help = "Install Claude Code from https://code.claude.com, run `claude` once and sign in."

    def installed(self):
        return bool(shutil.which("claude"))

    def signed_in(self):
        if in_cloud():
            return True  # a cloud session is already running as the user
        try:
            r = subprocess.run([shutil.which("claude"), "auth", "status"], capture_output=True, text=True, timeout=30)
            return bool(json.loads(r.stdout).get("loggedIn"))
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return False

    def _run(self, prompt, schema):
        args = [shutil.which("claude"), "-p", "--output-format", "json", "--tools", "",
                "--json-schema", json.dumps(schema), "--no-session-persistence", "--strict-mcp-config"]
        if model():
            args += ["--model", model()]
        with empty_dir() as cwd:
            r = run_command(args, prompt, cwd)
        try:
            reply = json.loads(r.stdout)
        except ValueError:
            fail(self.label, r.stderr or r.stdout)
        if reply.get("is_error") or reply.get("structured_output") is None:
            fail(self.label, str(reply.get("result") or r.stderr or reply.get("subtype")))
        return reply["structured_output"]
