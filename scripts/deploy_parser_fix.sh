#!/usr/bin/env bash
set -euo pipefail
BASE="${BASE_URL:-http://localhost:8000}"
curl -sf -X POST "$BASE/api/v1/demo/restore-schema" >/dev/null
curl -sf -X POST "$BASE/api/v1/demo/deploy-parser-v2" && echo " -> parser v2 deployed"
