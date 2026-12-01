# AIYYKF backend image (T44).
#
# Build context is demos/aiyykf/ (NOT backend/), because the image must ship
# both the package tree and the assets the package resolves at runtime:
#   backend/src/aiyykf/...  -> parents[4]/assets/catalogs/metrics-v1.yaml
#   backend/src/aiyykf/...  -> parents[4]/assets/reviewed-corpus/
# Therefore:
#   docker build -t aiyykf-backend:local -f backend/Dockerfile .
#
# Multi-stage: wheels are built with build tooling present, then only the
# installed site-packages are copied into a slim runtime image.
#
# The runtime image expects:
#   AIYYKF_ROOT       - the writable root that holds var/ and reports/
#   AIYYKF_MODEL_*    - model provider config (passed through by compose)
# Nothing about the model is baked in; the image is model-agnostic.

ARG PYTHON_IMAGE=python:3.12-slim-bookworm
FROM ${PYTHON_IMAGE} AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /wheels

# The lock file pins the full transitive closure; installing from it keeps
# the container identical to the verified CI environment.
COPY backend/requirements.lock ./
RUN pip install --upgrade pip && \
    pip install --prefix=/install -r requirements.lock


FROM ${PYTHON_IMAGE} AS runtime

ARG GIT_REVISION=unknown
LABEL org.opencontainers.image.revision=$GIT_REVISION

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    AIYYKF_ROOT=/app

# curl is used by the container healthcheck.
RUN apt-get update && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

COPY --from=builder /install /usr/local

WORKDIR /app
COPY backend/src/ /app/src/
COPY assets/ /app/assets/
# E2E 修复（eval 题集必须进镜像）：评测 job 要读 /app/eval/*.json。
# 与 AIYYKF_ROOT=/app 的 eval_root 解析对齐（<root>/eval）；
# 属主在下方 chown -R aiyykf:aiyykf /app 一并处理，只读可执行。
COPY eval/ /app/eval/

# Non-root: the app only ever writes under /app/var.
RUN useradd --create-home --uid 10001 aiyykf && \
    mkdir -p /app/var /app/reports && \
    chown -R aiyykf:aiyykf /app
USER aiyykf

EXPOSE 8765

# Liveness only. Readiness (/health/ready) additionally requires a model
# key and Qdrant; marking the container unhealthy on that would take the
# whole demo down whenever the model is not configured.
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
  CMD curl -fsS http://127.0.0.1:8765/health/live || exit 1

CMD ["python", "-m", "uvicorn", "aiyykf.main:create_app_factory", "--factory", "--host", "0.0.0.0", "--port", "8765"]
