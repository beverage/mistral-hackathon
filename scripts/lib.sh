#!/usr/bin/env bash
# Shared paths and Compose wrappers. Source this file; do not run it.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FORECAST="$ROOT/vendor/clickhouse-timeseries-ai"
STACK="$ROOT/vendor/agentic-data-stack"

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
