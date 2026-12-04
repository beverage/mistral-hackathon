#!/usr/bin/env bash
# Verify that both stacks are up and that nothing is published beyond loopback.
# Exits non-zero if any check fails. Changes nothing, so it runs from a worktree too.
set -uo pipefail

source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

fail=0
ok()  { echo "ok    $1"; }
bad() { echo "FAIL  $1"; fail=1; }

# 1. Forecast from SQL: one query through ClickHouse to the model and back.
#    Expects 3 future steps, each with a median inside its q10..q90 band.
sql="SELECT count(), countIf(f.2 <= f.1 AND f.1 <= f.3)
     FROM (SELECT arrayJoin(aiForecast(arrayMap(x -> toFloat64(x % 24), range(240)), 3)) AS f)
     FORMAT TSV"
out="$(curl -fsS --max-time 200 "http://127.0.0.1:8125/" --data-binary "$sql" 2>&1)"
if [ "$out" = "$(printf '3\t3')" ]; then ok "forecast from SQL (port 8125)"; else bad "forecast from SQL: $out"; fi

# 2. Model service health.
if curl -fsS -o /dev/null --max-time 5 "http://127.0.0.1:8091/healthz"; then ok "model service (port 8091)"; else bad "model service (port 8091)"; fi

# 3. Langfuse and LibreChat answer.
if curl -fsS -o /dev/null --max-time 5 "http://127.0.0.1:3000/api/public/health"; then ok "Langfuse (port 3000)"; else bad "Langfuse (port 3000)"; fi
if curl -fsS -o /dev/null --max-time 5 "http://127.0.0.1:3080/health"; then ok "LibreChat (port 3080)"; else bad "LibreChat (port 3080)"; fi

# 4. Every published port of both projects is bound to loopback.
open_ports="$(for project in clickhouse-timeseries-ai agentic-data-stack; do
  docker ps --filter "label=com.docker.compose.project=$project" --format '{{.Names}} {{.Ports}}'
done | grep -E '(0\.0\.0\.0|\[::\]):[0-9]+->' || true)"
if [ -z "$open_ports" ]; then ok "all published ports are loopback only"; else bad "ports published beyond loopback:"; echo "$open_ports"; fi

# 5. vendor/ is unmodified. It is the primary checkout's: a worktree has none.
for name in clickhouse-timeseries-ai agentic-data-stack; do
  if [ -z "$(git -C "$PRIMARY/vendor/$name" status --porcelain --untracked-files=no 2>&1)" ]; then
    ok "vendor/$name unmodified"
  else
    bad "vendor/$name has local edits, or is missing"
  fi
done

# 6. LibreChat reads our config and has a Mistral key (the key is not printed).
librechat="agentic-data-stack-librechat-1"
if [ "$(docker exec "$librechat" sh -c 'echo "$CONFIG_PATH"' 2>/dev/null)" = "/app/librechat.hack.yaml" ]; then
  ok "LibreChat reads config/librechat.yaml"
else
  bad "LibreChat does not read config/librechat.yaml"
fi
if docker exec "$librechat" sh -c 'test -n "$MISTRAL_API_KEY"' 2>/dev/null; then
  ok "LibreChat has a Mistral key"
else
  bad "LibreChat has no Mistral key: run scripts/up.sh from a shell that has MISTRAL_API_KEY"
fi

# 7. Our MCP server is started by hand, so this is a note and not a failure.
if curl -s -o /dev/null --max-time 3 "http://127.0.0.1:8765/mcp"; then
  echo "note  our MCP server is running (port 8765)"
else
  echo "note  our MCP server is not running: uv run python -m hack.server, then restart LibreChat"
fi

exit $fail
