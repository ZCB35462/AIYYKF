# AIYYKF frontend image (T44).
#
# Build context is demos/aiyykf/frontend/ :
#   docker build -t aiyykf-frontend:local -f frontend/Dockerfile frontend
#
# Two stages: npm ci installs from the committed lock file, the production
# bundle is served by nginx. nginx also reverse-proxies /api to the backend
# so the browser only ever talks to one origin (no CORS, no hardcoded host).

ARG NODE_IMAGE=node:24-bookworm
ARG NGINX_IMAGE=nginx:1.27-bookworm
FROM ${NODE_IMAGE} AS builder

ENV NPM_CONFIG_UPDATE_NOTIFIER=false \
    NPM_CONFIG_FUND=false

WORKDIR /build

# Copy manifests first so the dependency layer is cached until they change.
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY tsconfig.json vite.config.ts vitest.config.ts index.html ./
COPY public/ ./public/
COPY src/ ./src/

RUN npm run build


FROM ${NGINX_IMAGE} AS runtime

ARG GIT_REVISION=unknown
LABEL org.opencontainers.image.revision=$GIT_REVISION

# nginx.conf proxies /api to the backend service and serves the built SPA.
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /build/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=5 \
  CMD curl -fsS http://127.0.0.1/healthz >/dev/null || exit 1
