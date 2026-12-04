#!/usr/bin/env bash
# Bring up both stacks on this laptop:
#   1. the forecast repo (Timestral behind ClickHouse SQL functions)
#   2. the Agentic Data Stack (LibreChat, Langfuse and their databases)
# Safe to re-run. Prints how long each step took.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/lib.sh"
primary_only
"$HERE/bootstrap.sh"

# Secrets for the stack are generated once into vendor/agentic-data-stack/.env
# (ignored by that repo's own .gitignore). The upstream script prints secrets,
# so its output is discarded. The login password is random, not the upstream
# default; read it from LANGFUSE_INIT_USER_PASSWORD in that file.
if [ ! -f "$STACK/.env" ]; then
  (
    cd "$STACK"
    USER_PASSWORD="$(openssl rand -hex 12)" ./scripts/generate-env.sh >/dev/null
    chmod 600 .env
  )
  echo "generated vendor/agentic-data-stack/.env"
fi

step() { # step <label> <command...>
  local label="$1"; shift
  local start=$SECONDS
  echo "== $label"
  "$@"
  echo "== $label: $((SECONDS - start)) s"
}

wait_http() { # wait_http <url> <timeout seconds>
  local url="$1" limit="$2" start=$SECONDS
  until curl -fsS -o /dev/null --max-time 5 "$url" 2>/dev/null; do
    if [ $((SECONDS - start)) -ge "$limit" ]; then
      echo "ERROR: $url not answering after $limit s" >&2
      return 1
    fi
    sleep 5
  done
}

# First start builds two images and downloads the weights: allow 20 minutes.
step "forecast stack ($TIMESERIES_MODEL)" \
  forecast_compose up --build -d --wait --wait-timeout 1200

# LibreChat gets the Mistral key from this shell (compose/stack.override.yml).
if [ -z "${MISTRAL_API_KEY:-}" ]; then
  echo "NOTE: MISTRAL_API_KEY is not set in this shell. LibreChat will have no Mistral key." >&2
fi

# No --wait here: the stack has a one-shot container that exits when done.
step "agentic data stack" stack_compose up -d

step "wait for Langfuse"  wait_http "http://127.0.0.1:3000/api/public/health" 600
step "wait for LibreChat" wait_http "http://127.0.0.1:3080/health" 600

# .env for our own code: where its Langfuse traces go.
"$HERE/make_env.sh"

echo
echo "up. Run scripts/check.sh to verify."
