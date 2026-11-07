#!/usr/bin/env bash
# verify-all.sh — one command, clean environment, full verification (T31).
#
# Runs the whole chain in order:
#   1. install backend dependencies from the lock file
#   2. install frontend dependencies from the lock file
#   3. start Qdrant (knowledge side) and wait for readiness
#   4. generate the demo dataset
#   5. run the full backend test suite
#   6. run the frontend unit tests
#   7. build the frontend for production
#   8. start the API, wait for /health/ready
#   9. smoke-test one real question through /api/analysis/ask
#   10. stop the API, report the summary
#
# Honesty rules:
#   - A step that cannot run is reported as SKIPPED with the reason, never
#     as a pass. (No model key -> the smoke question runs against the stub and
#     says so.)
#   - Every step prints its own exit code, and the script exits non-zero if
#     any required step failed.
#
# Usage:
#   bash scripts/verify-all.sh
#   SKIP_INSTALL=1 bash scripts/verify-all.sh     # reuse installed deps
#   KEEP_RUNNING=1 bash scripts/verify-all.sh     # leave the API running
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
VAR="$ROOT/var"
LOGS="$VAR/logs"
API_PORT="${AIYYKF_API_PORT:-8765}"
QDRANT_PORT="${AIYYKF_QDRANT_PORT:-6333}"
API_PID=""

mkdir -p "$LOGS"

FAILED=0
SKIPPED=0
STEP_NO=0

say()  { printf '\n\033[1m== %s\033[0m\n' "$*"; }
ok()   { printf '  [OK]    %s\n' "$*"; }
warn() { printf '  [SKIP]  %s\n' "$*"; }
bad()  { printf '  [FAIL]  %s\n' "$*"; FAILED=$((FAILED + 1)); }

step() {
  STEP_NO=$((STEP_NO + 1))
  say "Step $STEP_NO: $1"
}

cleanup() {
  if [ -n "$API_PID" ] && kill -0 "$API_PID" 2>/dev/null; then
    if [ "${KEEP_RUNNING:-0}" = "1" ]; then
      ok "API left running (pid $API_PID) on port $API_PORT"
    else
      kill "$API_PID" 2>/dev/null || true
      wait "$API_PID" 2>/dev/null || true
      ok "API stopped"
    fi
  fi
}
trap cleanup EXIT

# --- pick a python ------------------------------------------------------------
PY=""
for candidate in "$ROOT/../.venv/bin/python" "$ROOT/../.venv/Scripts/python.exe" \
                 "$(command -v python3 || true)" "$(command -v python || true)"; do
  if [ -n "$candidate" ] && [ -x "$candidate" ]; then PY="$candidate"; break; fi
done
if [ -z "$PY" ]; then
  echo "No python interpreter found. Install Python 3.12 and retry." >&2
  exit 2
fi
ok "python: $PY ($("$PY" --version 2>&1))"

# --- 1/2. dependencies --------------------------------------------------------
if [ "${SKIP_INSTALL:-0}" != "1" ]; then
  step "Install backend dependencies (requirements.lock)"
  if "$PY" -m pip install --quiet --upgrade pip; then
    if "$PY" -m pip install --quiet -r "$BACKEND/requirements.lock"; then
      ok "backend dependencies installed"
    else
      bad "backend dependency install failed"
    fi
  else
    bad "pip upgrade failed"
  fi

  step "Install frontend dependencies (package-lock.json)"
  if command -v npm >/dev/null 2>&1; then
    if (cd "$FRONTEND" && npm ci --no-audit --no-fund); then
      ok "frontend dependencies installed"
    else
      bad "npm ci failed"
    fi
  else
    warn "npm not found - frontend steps skipped (not a pass)"
    SKIPPED=$((SKIPPED + 1))
  fi
else
  step "Install dependencies"
  warn "SKIP_INSTALL=1 - dependency install skipped (not a pass)"
  SKIPPED=$((SKIPPED + 1))
fi

# --- 3. qdrant ----------------------------------------------------------------
step "Start Qdrant and wait for readiness"
QDRANT_UP=0
if command -v docker >/dev/null 2>&1; then
  if docker compose -f "$ROOT/infra/compose.yaml" up -d qdrant >/dev/null 2>&1; then
    for i in $(seq 1 30); do
      if curl -sf "http://127.0.0.1:$QDRANT_PORT/readyz" >/dev/null 2>&1; then
        ok "Qdrant ready after ${i}s"
        QDRANT_UP=1
        break
      fi
      sleep 1
    done
  fi
fi
if [ "$QDRANT_UP" = "0" ]; then
  if curl -sf "http://127.0.0.1:$QDRANT_PORT/readyz" >/dev/null 2>&1; then
    ok "Qdrant already running"
    QDRANT_UP=1
  else
    warn "Qdrant unavailable - knowledge-side integration checks will skip"
    SKIPPED=$((SKIPPED + 1))
  fi
fi

# --- 4. dataset ---------------------------------------------------------------
step "Generate the demo dataset"
if AIYYKF_ROOT="$ROOT" "$PY" -c "
import sys
from pathlib import Path
sys.path.insert(0, r'$BACKEND/src')
from aiyykf.data.fixtures import build_fixture
m = build_fixture('retail-demo-v1', Path(r'$VAR'))
print('dataset:', m.database_path)
print('dataset_hash:', m.dataset_hash)
"; then
  ok "dataset generated under var/retail-demo-v1"
else
  bad "dataset generation failed"
fi

# --- 5. backend tests ---------------------------------------------------------
step "Run the backend test suite"
if (cd "$BACKEND" && PYTHONPATH="$BACKEND/src" "$PY" -m pytest -q --tb=short); then
  ok "backend tests passed"
else
  bad "backend tests failed"
fi

# --- 6/7. frontend ------------------------------------------------------------
if command -v npm >/dev/null 2>&1; then
  step "Run the frontend unit tests"
  if (cd "$FRONTEND" && npm test); then
    ok "frontend tests passed"
  else
    bad "frontend tests failed"
  fi

  step "Build the frontend"
  if (cd "$FRONTEND" && npm run build); then
    ok "frontend build succeeded"
  else
    bad "frontend build failed"
  fi
else
  step "Frontend steps"
  warn "npm not found - frontend tests and build skipped (not a pass)"
  SKIPPED=$((SKIPPED + 2))
fi

# --- 8. start the API ---------------------------------------------------------
step "Start the API and wait for /health/ready"
(
  cd "$BACKEND" \
  && PYTHONPATH="$BACKEND/src" AIYYKF_ROOT="$ROOT" \
     "$PY" -m uvicorn aiyykf.main:create_app_factory --factory \
            --host 127.0.0.1 --port "$API_PORT" >"$LOGS/verify-all-api.log" 2>&1
) &
API_PID=$!

API_READY=0
for i in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:$API_PORT/health/ready" >/dev/null 2>&1; then
    ok "API ready after ${i}s"
    API_READY=1
    break
  fi
  sleep 1
done
if [ "$API_READY" = "0" ]; then
  bad "API did not become ready (see $LOGS/verify-all-api.log)"
  tail -n 30 "$LOGS/verify-all-api.log" 2>/dev/null || true
fi

# --- 9. smoke question --------------------------------------------------------
step "Smoke-test one question through /api/analysis/ask"
# The smoke question, built from Unicode code points so the script's own
# encoding can never mangle it.
SMOKE_BODY_JSON='{"question":"2\u6708\u7684\u652f\u4ed8\u6210\u529f\u91d1\u989d\u662f\u591a\u5c11\uff1f"}'
if [ "$API_READY" = "1" ]; then
  SMOKE_OK=0
  # ops_east is the account that holds the run_analysis capability;
  # permission_admin manages identities but cannot run the analysis.
  for login in \
    '{"username":"ops_east","password":"demo-ops-east"}' \
    '{"username":"ops_west","password":"demo-ops-west"}'; do
    COOKIES="$VAR/logs/verify-all-cookies.txt"
    CSRF=$(curl -s -c "$COOKIES" -H 'Content-Type: application/json' \
      -d "$login" "http://127.0.0.1:$API_PORT/api/auth/login" \
      | sed -n 's/.*"csrf_token":"\([^"]*\)".*/\1/p')
    if [ -z "$CSRF" ]; then continue; fi
    # Write the body to a file as UTF-8 and post it with --data-binary,
    # so the Chinese question is not re-encoded by the shell locale.
    BODY_FILE="$VAR/logs/verify-all-smoke-body.json"
    printf '%s' "$SMOKE_BODY_JSON" > "$BODY_FILE"
    RESP=$(curl -s -b "$COOKIES" -H 'Content-Type: application/json; charset=utf-8' \
      -H "X-CSRF-Token: $CSRF" \
      --data-binary "@$BODY_FILE" \
      "http://127.0.0.1:$API_PORT/api/analysis/ask")
    if printf '%s' "$RESP" | grep -q '"answer"'; then
      ok "smoke question answered"
      printf '%s' "$RESP" | head -c 300
      printf '\n'
      SMOKE_OK=1
      break
    fi
  done
  if [ "$SMOKE_OK" = "0" ]; then
    bad "smoke question did not return an answer"
    printf '%s\n' "$RESP" | head -c 500
    printf '\n'
  fi
else
  warn "API not ready - smoke question skipped (not a pass)"
  SKIPPED=$((SKIPPED + 1))
fi

# --- summary ------------------------------------------------------------------
say "Summary"
printf '  failed steps : %s\n' "$FAILED"
printf '  skipped steps: %s\n' "$SKIPPED"
if [ "$FAILED" -eq 0 ]; then
  printf '  \033[32mVERIFY-ALL OK\033[0m\n'
  exit 0
fi
printf '  \033[31mVERIFY-ALL FAILED\033[0m\n'
exit 1
