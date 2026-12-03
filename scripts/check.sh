#!/usr/bin/env bash
# Verify that both stacks are up and that nothing is published beyond loopback.
# Exits non-zero if any check fails.
set -uo pipefail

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

# 5. vendor/ is unmodified.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
for name in clickhouse-timeseries-ai agentic-data-stack; do
  if [ -z "$(git -C "$root/vendor/$name" status --porcelain --untracked-files=no)" ]; then
    ok "vendor/$name unmodified"
  else
    bad "vendor/$name has local edits"
  fi
done

exit $fail
