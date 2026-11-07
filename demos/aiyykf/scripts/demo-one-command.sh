#!/usr/bin/env bash
# demo-one-command.sh - bring the whole demo up and prove it answers (T44).
#
# One command for someone who has never seen this repo:
#
#   bash scripts/demo-one-command.sh
#
# It does, in order:
#   1. load the model configuration from .env
#   2. check that the demo ports are free
#   3. build and start the three compose services (backend / frontend / qdrant)
#   4. wait for the backend to become healthy
#   5. log in twice: permission_admin (dataset ops) and ops_east (asking)
#   6. generate the retail demo dataset and wait for the job to finish
#   7. activate that dataset
#   8. ask one real question and print the answer
#
# Honesty rules:
#   - Every step prints its own result. A step that cannot run is reported
#     as SKIP with the reason, never as a pass.
#   - The smoke answer is printed verbatim. If the model is not configured
#     the backend answers from its scripted stub and says so - the script
#     reports that instead of pretending a real model answered.
#
# Usage:
#   bash scripts/demo-one-command.sh              # build + start + demo
#   KEEP_UP=0 bash scripts/demo-one-command.sh    # stop the stack at the end
#   SKIP_BUILD=1 bash scripts/demo-one-command.sh  # reuse existing images
#
# Environment overrides:
#   AIYYKF_API_PORT / AIYYKF_FRONTEND_PORT   host ports (default 8765 / 5173)
#   AIYYKF_DEMO_DATASET                      dataset name (default retail-demo-v1)

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$ROOT/infra/compose.yaml"
# Explicit overrides must survive loading .env, so remember them first.
# (.env carries its own AIYYKF_API_PORT / _FRONTEND_PORT for the local dev
#  server; a caller who passes them explicitly means it.)
PORT_OVERRIDE_API="${AIYYKF_API_PORT:-}"
PORT_OVERRIDE_WEB="${AIYYKF_FRONTEND_PORT:-}"
DATASET_OVERRIDE="${AIYYKF_DEMO_DATASET:-}"

WORKDIR="$(mktemp -d)"

say()  { printf '\n\033[1m== %s\033[0m\n' "$*"; }
ok()   { printf '  [OK]    %s\n' "$*"; }
warn() { printf '  [SKIP]  %s\n' "$*"; }
bad()  { printf '  [FAIL]  %s\n' "$*"; FAILED=$((FAILED + 1)); }

FAILED=0

cleanup() {
  if [ "${KEEP_UP:-1}" = "0" ]; then
    say "Stopping the stack"
    docker compose -f "$COMPOSE_FILE" down >/dev/null 2>&1
    ok "stack stopped"
  fi
  rm -rf "$WORKDIR"
}
trap cleanup EXIT

# A python interpreter is only needed to pretty-print the answer.
# On Windows the Microsoft Store stub named python3 opens the Store and exits
# with an error, so each candidate is actually executed before being used.
PYTHON_BIN=""
for candidate in python3 python python3.12; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c "import sys" >/dev/null 2>&1; then
    PYTHON_BIN="$candidate"
    break
  fi
done

# --- 1. load the model configuration ----------------------------------------
# The compose file interpolates ${AIYYKF_MODEL_*} from the environment. Docker
# Compose only reads a .env file that sits next to the compose file, but ours
# lives in the project root, so it is loaded here and exported.
say "Load the model configuration"
if [ -f "$ROOT/.env" ]; then
  set -a
  . "$ROOT/.env"
  set +a
  ok "loaded $ROOT/.env"
else
  warn "no $ROOT/.env found; the stack will run without a model key"
fi
if [ -n "${AIYYKF_MODEL_API_KEY:-}" ]; then
  ok "model key present (${AIYYKF_MODEL_PROVIDER:-?}/${AIYYKF_MODEL_NAME:-?})"
else
  warn "no model key: the agent will answer from the scripted stub and say so"
fi

# Re-apply the explicit overrides now that .env has been loaded.
if [ -n "$PORT_OVERRIDE_API" ]; then export AIYYKF_API_PORT="$PORT_OVERRIDE_API"; fi
if [ -n "$PORT_OVERRIDE_WEB" ]; then export AIYYKF_FRONTEND_PORT="$PORT_OVERRIDE_WEB"; fi
if [ -n "$DATASET_OVERRIDE" ]; then export AIYYKF_DEMO_DATASET="$DATASET_OVERRIDE"; fi
API_PORT="${AIYYKF_API_PORT:-8765}"
WEB_PORT="${AIYYKF_FRONTEND_PORT:-5173}"
API_BASE="http://127.0.0.1:$API_PORT"
WEB_BASE="http://127.0.0.1:$WEB_PORT"
DEMO_DATASET="${AIYYKF_DEMO_DATASET:-retail-demo-v1}"

# --- 2. check the ports ------------------------------------------------------
say "Check that the demo ports are free"
PORT_BUSY=0
# Portable check: ask the port who is there. If something answers and it is
# NOT an AIYYKF health endpoint, the demo would silently land on the wrong
# server (a stray vite dev server on 5173 is the classic case).
for port in $API_PORT $WEB_PORT; do
  RESP=$(curl -s --max-time 2 "http://127.0.0.1:$port/health/live" 2>/dev/null || true)
  if [ -n "$RESP" ] && ! printf "%s" "$RESP" | grep -q "alive"; then
    echo "  port $port is already serving something that is not AIYYKF." >&2
    echo "  Stop it, or set AIYYKF_API_PORT / AIYYKF_FRONTEND_PORT." >&2
    PORT_BUSY=1
  fi
done
if [ "$PORT_BUSY" = "1" ]; then
  bad "the demo ports are taken"
  exit 1
fi
ok "ports $API_PORT and $WEB_PORT are free"

# --- 3. start the stack ------------------------------------------------------
say "Build and start the stack (backend + frontend + qdrant)"
if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is required. Install Docker Desktop and retry." >&2
  exit 2
fi
if [ "${SKIP_BUILD:-0}" = "1" ]; then
  BUILD_ARGS=""
else
  BUILD_ARGS="--build"
fi
if docker compose -f "$COMPOSE_FILE" up -d $BUILD_ARGS; then
  ok "containers started"
else
  bad "docker compose up failed"
  docker compose -f "$COMPOSE_FILE" logs --tail 40 >&2 || true
  exit 1
fi

# --- 4. wait for the backend -------------------------------------------------
say "Wait for the backend to become healthy"
API_READY=0
for i in $(seq 1 60); do
  if curl -sf "$API_BASE/health/live" >/dev/null 2>&1; then
    ok "backend is live (after ${i}s)"
    API_READY=1
    break
  fi
  sleep 1
done
if [ "$API_READY" = "0" ]; then
  bad "backend did not come up"
  docker compose -f "$COMPOSE_FILE" logs --tail 40 backend >&2 || true
  exit 1
fi

# --- 5. log in ---------------------------------------------------------------
# Two accounts, because the capabilities are deliberately separated:
#   permission_admin -> publish_config (generate + activate a dataset)
#   ops_east        -> run_analysis   (ask a question)
# Using one account for both would need a privilege the operator must not
# have, so the demo logs in as each for its own job.
say "Log in (admin for dataset ops, operator for questions)"
# Two cookie jars: each login replaces the session cookie, so the admin
# session must not be overwritten by the operator login.
ADMIN_JAR="$WORKDIR/admin-cookies.txt"
OP_JAR="$WORKDIR/op-cookies.txt"
login() {
  local jar="$1" user="$2" pass="$3"
  local body resp
  body="{\"username\":\"$user\",\"password\":\"$pass\"}"
  resp=$(curl -s -c "$jar" -H "Content-Type: application/json" \
    -d "$body" "$API_BASE/api/auth/login")
  printf "%s" "$resp" | sed -n "s/.*\"csrf_token\":\"\([^\"]*\)\".*/\1/p"
}

ADMIN_CSRF=$(login "$ADMIN_JAR" permission_admin demo-admin)
if [ -z "$ADMIN_CSRF" ]; then
  bad "admin login failed"
  echo "  the seeded demo accounts should exist; check the backend logs." >&2
  exit 1
fi
ok "logged in as permission_admin (dataset operations)"

OP_CSRF=$(login "$OP_JAR" ops_east demo-ops-east)
if [ -z "$OP_CSRF" ]; then
  bad "operator login failed"
  exit 1
fi
ok "logged in as ops_east (asking questions)"

# --- 6. generate the dataset -------------------------------------------------
say "Generate the demo dataset ($DEMO_DATASET)"
REQ_ID="demo-one-command-$(date +%s)"
JOB_RESP=$(curl -s -b "$ADMIN_JAR" -H "Content-Type: application/json" \
  -H "X-CSRF-Token: $ADMIN_CSRF" \
  -d "{\"request_id\":\"$REQ_ID\",\"dataset_name\":\"$DEMO_DATASET\",\"seed\":20261024}" \
  "$API_BASE/api/admin/datasets/jobs")
JOB_ID=$(printf "%s" "$JOB_RESP" | sed -n "s/.*\"job_id\":\"\([^\"]*\)\".*/\1/p")
if [ -z "$JOB_ID" ]; then
  bad "could not start the dataset job"
  printf "%s\n" "$JOB_RESP" | head -c 400
  printf "\n"
  warn "the stack is up; you can still open the UI"
  exit 1
fi
ok "dataset job started ($JOB_ID)"

JOB_STATE=""
for i in $(seq 1 60); do
  JOB_RESP=$(curl -s -b "$ADMIN_JAR" "$API_BASE/api/admin/datasets/jobs/$JOB_ID")
  JOB_STATE=$(printf "%s" "$JOB_RESP" | sed -n "s/.*\"state\":\"\([^\"]*\)\".*/\1/p")
  case "$JOB_STATE" in
    succeeded) break ;;
    failed|cancelled) break ;;
  esac
  sleep 1
done
if [ "$JOB_STATE" = "succeeded" ]; then
  ok "dataset generated"
else
  bad "dataset job ended in state=$JOB_STATE"
  printf "%s\n" "$JOB_RESP" | head -c 400
  printf "\n"
fi

# --- 7. activate -------------------------------------------------------------
say "Activate the dataset"
ACTIVATE_RESP=$(curl -s -b "$ADMIN_JAR" -H "Content-Type: application/json" \
  -H "X-CSRF-Token: $ADMIN_CSRF" \
  -d "{\"dataset_id\":\"$DEMO_DATASET\"}" \
  "$API_BASE/api/admin/datasets/activate")
if printf "%s" "$ACTIVATE_RESP" | grep -q "\"dataset_id\""; then
  ok "dataset activated ($DEMO_DATASET)"
else
  bad "activation failed"
  printf "%s\n" "$ACTIVATE_RESP" | head -c 400
  printf "\n"
fi

# --- 8. ask one question -----------------------------------------------------
say "Ask one real question"
# The body is written as UTF-8 and posted with --data-binary so the Chinese
# question is never re-encoded by the shell locale.
BODY_FILE="$WORKDIR/ask.json"
printf "%s" "{\"question\":\"2\u6708\u7684\u652f\u4ed8\u6210\u529f\u91d1\u989d\u662f\u591a\u5c11\uff1f\"}" > "$BODY_FILE"
ANSWER=$(curl -s -b "$OP_JAR" -H "Content-Type: application/json; charset=utf-8" \
  -H "X-CSRF-Token: $OP_CSRF" \
  --data-binary "@$BODY_FILE" \
  "$API_BASE/api/analysis/ask")
if printf "%s" "$ANSWER" | grep -q "\"answer\""; then
  ok "the stack answered"
  printf "%s" "$ANSWER" > "$WORKDIR/answer.json"
  if [ -n "$PYTHON_BIN" ]; then
    "$PYTHON_BIN" "$ROOT/scripts/print_demo_answer.py" "$WORKDIR/answer.json"
  else
    warn "no python interpreter found; showing the raw response instead"
    printf "%s\n" "$ANSWER" | head -c 600
    printf "\n"
  fi
else
  bad "the stack did not answer"
  printf "%s" "$ANSWER" | head -c 400
  printf "\n"
fi

# --- summary -----------------------------------------------------------------
say "Summary"
printf "  UI        : %s\n" "$WEB_BASE"
printf "  API       : %s\n" "$API_BASE"
printf "  failed    : %s\n" "$FAILED"
if [ "$FAILED" -eq 0 ]; then
  printf "  \033[32mDEMO READY\033[0m\n"
  printf "  Open %s and log in with ops_east / demo-ops-east\n" "$WEB_BASE"
  exit 0
fi
printf "  \033[31mDEMO INCOMPLETE\033[0m\n"
exit 1
