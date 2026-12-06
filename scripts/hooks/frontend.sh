#!/usr/bin/env bash
# Run a frontend tool from inside frontend/ on the staged files pre-commit passes (repo-relative paths).
#   scripts/hooks/frontend.sh prettier|eslint|typecheck [files...]
set -euo pipefail

# The frontend needs Node >= 22 (frontend/.nvmrc). Git hooks often get an older default node,
# or none at all (Git GUIs skip the shell profile), so switch through nvm when needed.
node_major() { node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0; }
if [[ "$(node_major)" -lt 22 && -s "${NVM_DIR:-$HOME/.nvm}/nvm.sh" ]]; then
  set +u
  . "${NVM_DIR:-$HOME/.nvm}/nvm.sh" >/dev/null
  nvm use 22 >/dev/null 2>&1 || true
  set -u
fi
if [[ "$(node_major)" -lt 22 ]]; then
  echo "Node 22+ is required for the frontend hooks (found $(node -v 2>/dev/null || echo none))." >&2
  exit 1
fi
cd "$(dirname "$0")/../../frontend"
if [[ ! -d node_modules ]]; then
  echo "frontend/node_modules is missing; run 'npm ci' in frontend/ first." >&2
  exit 1
fi

tool="$1"; shift
files=()
for f in "$@"; do files+=("${f#frontend/}"); done

case "$tool" in
  prettier) node_modules/.bin/prettier --write --ignore-unknown "${files[@]}" ;;
  eslint) node_modules/.bin/eslint --fix --max-warnings 0 "${files[@]}" ;;
  typecheck) node_modules/.bin/tsc -b --noEmit ;;
  *) echo "unknown tool $tool" >&2; exit 2 ;;
esac
