#!/usr/bin/env bash
# Shared paths and Compose wrappers. Source this file; do not run it.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# The primary checkout is the folder that was cloned, as against a worktree made from it (git worktree add).
# The stacks belong to it: its vendor/ holds the passwords their volumes were first started with, and Compose
# names the two projects after the folders there, so a second copy started from a worktree would fight the first.
common="$(git -C "$ROOT" rev-parse --git-common-dir 2>/dev/null || true)"
case "$common" in
  "") PRIMARY="$ROOT" ;;                            # not a git checkout
  /*) PRIMARY="$(cd "$common/.." && pwd)" ;;        # a worktree: git names the primary checkout's .git in full
  *)  PRIMARY="$(cd "$ROOT/$common/.." && pwd)" ;;  # the primary checkout itself: ".git"
esac
FORECAST="$PRIMARY/vendor/clickhouse-timeseries-ai"
STACK="$PRIMARY/vendor/agentic-data-stack"

primary_only() {
  if [ "$ROOT" != "$PRIMARY" ]; then
    echo "ERROR: $(basename "$0") runs from the primary checkout only: $PRIMARY" >&2
    echo "Every worktree on this laptop shares its stacks. To try a change to compose/ or config/, switch the" >&2
    echo "primary checkout to your branch and run it there." >&2
    exit 1
  fi
}

# Timestral only. The forecast repo defaults to TimesFM, whose weights are
# non-commercial, so the model is always set explicitly.
export TIMESERIES_MODEL="${TIMESERIES_MODEL:-timestral-209m}"
case "$TIMESERIES_MODEL" in
  timestral-*) ;;
  *) echo "ERROR: TIMESERIES_MODEL=$TIMESERIES_MODEL. Only Timestral is allowed here." >&2; exit 1 ;;
esac

forecast_compose() {
  docker compose -f "$FORECAST/compose.yaml" "$@"
}

# Compose lets shell variables override the project's .env. A real
# OPENAI_API_KEY in the shell would be passed into the stack's rag_api
# container. So every name defined in the stack's .env is unset first, and the
# file's own values (provider keys are "user_provided") always win.
stack_compose() {
  (
    while IFS='=' read -r key _; do
      case "$key" in
        ''|\#*) continue ;;
      esac
      unset "$key" 2>/dev/null || true
    done < "$STACK/.env"
    docker compose -f "$STACK/docker-compose.yml" -f "$ROOT/compose/stack.override.yml" "$@"
  )
}
