#!/usr/bin/env bash
set -euo pipefail
BASE="${BASE_URL:-http://localhost:8000}"
curl -sf -X POST "$BASE/api/v1/demo/inject-schema-drift" && echo " -> drift injected"
