#!/usr/bin/env bash
# Installs the essentials in a Claude Code cloud session. Always exits 0, because a failed setup script can stop the
# session from starting. The find-jobs skill checks what's missing and runs this again if it needs to.
cd "$(dirname "$0")/.." || exit 0
command -v uv >/dev/null || pip install --quiet uv || true
uv sync --quiet --no-dev || echo "JobPilot's packages didn't install. Is 'Allow package managers' ticked?"
git config core.hooksPath .githooks || true
# The browser is only needed for applying, so searching still works if this download is blocked.
timeout 150 uv run --no-sync playwright install --with-deps chromium >/dev/null 2>&1 \
  || echo "The browser for filling in forms isn't installed. Searching still works."
exit 0
