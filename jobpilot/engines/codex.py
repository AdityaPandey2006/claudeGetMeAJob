import json
import shutil
import subprocess
from pathlib import Path

from . import AIEngine, empty_dir, fail, model, run_command


class Codex(AIEngine):
    name, label = "codex", "Codex"
    install_help = "Install Codex from https://developers.openai.com/codex, then run `codex login`."

    def installed(self):
        return bool(shutil.which("codex"))

    def signed_in(self):
        try:
            return subprocess.run([shutil.which("codex"), "login", "status"], capture_output=True,
                                  timeout=30).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _run(self, prompt, schema):
        with empty_dir() as io, empty_dir() as cwd:
            schema_file, out = Path(io) / "schema.json", Path(io) / "out.json"
            schema_file.write_text(json.dumps(schema), encoding="utf-8")
            args = [shutil.which("codex"), "exec", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral",
                    "--output-schema", str(schema_file), "--output-last-message", str(out)]
            if model():
                args += ["--model", model()]
            r = run_command([*args, "-"], prompt, cwd)
            if r.returncode or not out.exists():
                fail(self.label, r.stderr or r.stdout)
            return json.loads(out.read_text(encoding="utf-8"))
