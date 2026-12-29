#!/usr/bin/env bash
# Sets up JobPilot the first time, then opens it in your browser.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$PATH"

if ! command -v uv >/dev/null; then
  echo "JobPilot needs uv, a free tool that installs the right version of Python for it."
  echo "This would run:  curl -LsSf https://astral.sh/uv/install.sh | sh"
  read -r -p "Install uv now? [y/N] " answer
  [[ "$answer" =~ ^[Yy] ]] || { echo "Install it from https://docs.astral.sh/uv/ and run this again."; exit 1; }
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi

echo "Getting things ready. The first time takes a minute or two."
uv sync --quiet --no-dev
if [ -d .git ]; then git config core.hooksPath .githooks; fi  # stops personal files being committed

if [ ! -f data/.setup-done ] && [ -t 0 ]; then
  echo
  echo "What would you like to install?"
  echo "  1  Essentials (recommended). Everything JobPilot needs, already done."
  echo "  2  Pick from 15 related projects. Opens on the Tools page."
  echo "  3  Everything. Shows the size and asks before downloading."
  read -r -p "Choose 1, 2 or 3 [1]: " choice
  case "$choice" in
    2) echo "Choose Tools at the top of the page when it opens." ;;
    3) uv run --no-sync jobpilot tools install --all ;;
  esac
  mkdir -p data && touch data/.setup-done
fi
exec uv run --no-sync jobpilot serve "$@"
