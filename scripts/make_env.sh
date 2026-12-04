#!/usr/bin/env bash
# Write .env for our own code: the local Langfuse project keys, copied from the
# stack's generated .env. Prints no secrets. An existing .env is left alone.
#
# To send traces to Langfuse Cloud instead, replace the three LANGFUSE_ lines.
# If the stack's .env is ever regenerated, delete .env and run this again.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/lib.sh"
primary_only

if [ -f "$ROOT/.env" ]; then
  echo ".env exists, left alone"
  exit 0
fi
if [ ! -f "$STACK/.env" ]; then
  echo "ERROR: $STACK/.env is missing. Run scripts/up.sh first." >&2
  exit 1
fi

umask 077
{
  echo "# Written by scripts/make_env.sh. Git-ignored; never commit."
  echo "# Local Langfuse from the Agentic Data Stack. Replace these three for Langfuse Cloud."
  grep -E '^LANGFUSE_(PUBLIC|SECRET)_KEY=' "$STACK/.env"
  echo "LANGFUSE_BASE_URL=http://localhost:3000"
  echo
  echo "# Your Mistral key, unless it is already exported in your shell."
  echo "# MISTRAL_API_KEY="
} > "$ROOT/.env"
echo "wrote .env (local Langfuse keys)"
