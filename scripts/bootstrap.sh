#!/usr/bin/env bash
# Clone the two upstream repos into vendor/ at pinned commits, and switch on
# the pre-commit guard. vendor/ is git-ignored and must stay unmodified:
# customise with the override files in compose/, never by editing vendor/.
set -euo pipefail

source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"
primary_only
VENDOR="$ROOT/vendor"

# Commits pass scripts/guard.py --staged first: keys, .env files and vendor/ stay out of them.
# One setting for the clone and every worktree made from it.
git -C "$ROOT" config core.hooksPath .githooks 2>/dev/null || true

# name | url | full commit id
PINS=(
  "clickhouse-timeseries-ai|https://github.com/clickhouse/clickhouse-timeseries-ai.git|8ea340275e4606b0210e9103a36ad2abf964af9c"
  "agentic-data-stack|https://github.com/ClickHouse/agentic-data-stack.git|8da0a6b463f8462f9f63a8f3b4e8e4da85670b70"
)

mkdir -p "$VENDOR"

for pin in "${PINS[@]}"; do
  IFS='|' read -r name url sha <<<"$pin"
  dir="$VENDOR/$name"

  if [ ! -d "$dir/.git" ]; then
    echo "cloning $name"
    git clone --quiet "$url" "$dir"
  fi

  if ! git -C "$dir" cat-file -e "$sha^{commit}" 2>/dev/null; then
    git -C "$dir" fetch --quiet origin
  fi
  git -C "$dir" -c advice.detachedHead=false checkout --quiet "$sha"

  head="$(git -C "$dir" rev-parse HEAD)"
  if [ "$head" != "$sha" ]; then
    echo "ERROR: $name is at $head, expected $sha" >&2
    exit 1
  fi

  # Tracked files must match the pin. Untracked files (a generated .env) are allowed.
  if [ -n "$(git -C "$dir" status --porcelain --untracked-files=no)" ]; then
    echo "ERROR: $name has local edits to tracked files. Use compose/ overrides instead." >&2
    git -C "$dir" status --short --untracked-files=no >&2
    exit 1
  fi

  echo "ok  $name @ ${sha:0:7}"
done
