#!/bin/sh
# Every check for the brain and the memory vault. Needs Node.js 18+ and Python 3.11+.
# Checks the last commit in a throwaway copy, so your own folder is left as it is.
set -eu
cd "$(dirname "$0")/../.."

for python in python3 python3.14 python3.13 python3.12 python3.11 none; do
  "$python" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null && break
done
if [ "$python" = none ]; then
  echo "Python 3.11 or newer is needed, for example: brew install python@3.13" >&2
  exit 1
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
trap 'exit 1' INT TERM

# A git hook sets these, and they would point the copy back here.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
[ -z "$(git status --porcelain)" ] || echo "Changes you have not committed are not checked." >&2
git clone --quiet . "$work/ecc"
cd "$work/ecc"
npm ci --ignore-scripts --no-audit --no-fund

node tests/lib/memory-vault.test.js
node tests/lib/memory-recall.test.js
node tests/lib/memory-recall-benchmark.js
node tests/scripts/memory.test.js
node tests/scripts/memory-mcp.test.js

"$python" -m venv "$work/venv"
"$work/venv/bin/pip" install --quiet -e './integrations/brain[openshell,dev]'
export PATH="$work/venv/bin:$PATH"
cd integrations/brain
ruff check .
ruff format --check .
python -m pytest -q
echo "All brain and memory checks passed on $(uname -s), commit $(git rev-parse --short HEAD)"
