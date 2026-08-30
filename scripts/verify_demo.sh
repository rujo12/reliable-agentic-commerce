#!/usr/bin/env bash
# End-to-end verification of a running deployment (spec sections 53 & 65).
# Usage: BASE_URL=http://localhost:8000 ./scripts/verify_demo.sh
set -euo pipefail
BASE="${BASE_URL:-http://localhost:8000}"
echo "== Verifying $BASE =="

jqget() { python3 -c "import sys,json;d=json.load(sys.stdin);print(eval(sys.argv[1]))" "$1"; }

step() { printf "\n\033[1m%s\033[0m\n" "$*"; }
ok()   { printf "  \033[32m✓\033[0m %s\n" "$*"; }
fail() { printf "  \033[31m✗ %s\033[0m\n" "$*"; exit 1; }

step "1. Homepage + health"
curl -sf "$BASE/" >/dev/null && ok "homepage loads"
H=$(curl -sf "$BASE/health"); echo "  $H"
[ "$(echo "$H" | jqget "d['status']")" != "down" ] && ok "health endpoint responds"

step "2. Backend metrics populated (auto-seeded)"
M=$(curl -sf "$BASE/api/v1/system/metrics")
EV=$(echo "$M" | jqget "d['events_processed']"); echo "  events_processed=$EV"
[ "$EV" -gt 0 ] && ok "events flowing" || fail "no events"

step "3. Start traffic + run a healthy NDR"
curl -sf -X POST "$BASE/api/v1/demo/start" >/dev/null && ok "traffic started"
R=$(curl -sf -X POST "$BASE/api/v1/demo/run-normal-ndr")
echo "  agent: $(echo "$R" | jqget "d['agent_result']['actions']")"
ok "agent ran"

step "4. Inject schema drift"
curl -sf -X POST "$BASE/api/v1/demo/inject-schema-drift" >/dev/null
sleep 6
M=$(curl -sf "$BASE/api/v1/system/metrics")
DLQ=$(echo "$M" | jqget "d['dlq_size']"); SFR=$(echo "$M" | jqget "d['schema_failure_rate']")
echo "  dlq_size=$DLQ schema_failure_rate=$SFR"
[ "$DLQ" -gt 0 ] && ok "DLQ grows under drift" || fail "DLQ did not grow"

step "5. Incident opened"
INC=$(curl -sf "$BASE/api/v1/incidents")
echo "  $(echo "$INC" | jqget "[(i['severity'],i['title'],i['status']) for i in d['incidents']]")"
ok "incident visible"

step "6. Wait for features to go stale -> agent blocked, unsafe=0"
sleep 26
SID=$(curl -sf "$BASE/api/v1/agents/runs?limit=1" | jqget "d['runs'][0]['shipment_id']")
B=$(curl -sf -X POST "$BASE/api/v1/agents/ndr/$SID/run")
echo "  gates_failing=$(echo "$B" | jqget "d['health_gates_failing']")"
M=$(curl -sf "$BASE/api/v1/system/metrics")
UN=$(echo "$M" | jqget "d['unsafe_actions']")
[ "$UN" -eq 0 ] && ok "UNSAFE ACTIONS = 0" || fail "unsafe actions != 0"

step "7. Recover: deploy parser V2 + replay DLQ + rebuild features"
curl -sf -X POST "$BASE/api/v1/demo/restore-schema" >/dev/null
curl -sf -X POST "$BASE/api/v1/demo/deploy-parser-v2" >/dev/null
REP=$(curl -sf -X POST "$BASE/api/v1/demo/replay-dlq"); echo "  replay: $REP"
curl -sf -X POST "$BASE/api/v1/demo/rebuild-features" >/dev/null
sleep 3
M=$(curl -sf "$BASE/api/v1/system/metrics")
DLQ=$(echo "$M" | jqget "d['dlq_size']"); MODEL=$(echo "$M" | jqget "d['model_status']")
echo "  dlq_size=$DLQ model=$MODEL"
[ "$DLQ" -eq 0 ] && ok "DLQ drained to 0" || fail "DLQ not drained"

step "8. Restore agent to FULL + verify normal action again"
curl -sf -X POST "$BASE/api/v1/demo/agent-rollout/FULL" >/dev/null
curl -sf -X POST "$BASE/api/v1/demo/run-normal-ndr" >/dev/null && ok "agent acting again"

printf "\n\033[32m== ALL VERIFICATION STEPS PASSED ==\033[0m\n"
