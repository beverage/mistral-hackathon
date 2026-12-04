#!/usr/bin/env bash
# Stop both stacks. Containers are removed; volumes (data, cached weights) are kept.
#
#   ./scripts/down.sh            stop, keep data
#   ./scripts/down.sh --volumes  stop and DELETE all data of both stacks
#
# Use --volumes whenever vendor/agentic-data-stack/.env is regenerated (for
# example after deleting vendor/): the databases keep the passwords they were
# first started with, so a new .env against old volumes cannot log in.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/lib.sh"
primary_only

args=()
case "${1:-}" in
  "") ;;
  --volumes) args+=(--volumes) ;;
  *) echo "usage: $0 [--volumes]" >&2; exit 2 ;;
esac

if [ -f "$STACK/.env" ]; then
  stack_compose down ${args[@]+"${args[@]}"}
fi
forecast_compose down ${args[@]+"${args[@]}"}
