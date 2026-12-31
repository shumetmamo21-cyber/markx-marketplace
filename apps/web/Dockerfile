# The MarkX web app's production image (blueprint F.13; D-091).
# Nothing here is deployed. A server builds it, or takes the one that GitHub built and signed (D-194).
#
#   docker build -t markx-web apps/web
#
# Three stages: the locked dependencies, the build (Next.js "standalone"
# output: the server and only the files it uses), and a small runtime that
# holds no development tool, no source and no secret, and runs as the
# unprivileged `node` user.
#
# The same image serves every server (D-194): GitHub builds it from the
# commit, and nothing of one server is in it. Decided at BUILD time is only
# MARKX_API_ORIGIN (only the laptop rewrite uses it; in production the
# reverse proxy sends /api to the API). Read at RUN time: MARKX_MEDIA_ORIGIN
# (the picture CDN), which the start (deploy/start.mjs) writes into the
# security policy of every answer (deploy/media-origin.mjs, F.6);
# MARKX_API_ORIGIN for server pages, MARKX_TURNSTILE_SITE_KEY (public),
# MARKX_ENV and MARKX_PUBLIC_ORIGIN. The start-up check
# (deploy/check-env.mjs) refuses a staging or production container without
# them.

# Pinned to the Node.js release CI uses (22), and to its exact content (D-103:
# the digest of the multi-platform index); bump both deliberately, with CI.
ARG NODE_IMAGE=node:22.23.5-bookworm-slim@sha256:e9f565d32859f0cbfb52125eafe8be39390f24dac302dc3cdf566e8ba3ab21ee
# The user the web server runs as (D-103): the base image's own `node` user,
# whose id is checked below instead of assumed. The production Compose file
# gives Next's cache folder to this id.
ARG MARKX_WEB_UID=1000
ARG MARKX_WEB_GID=1000

FROM ${NODE_IMAGE} AS deps
WORKDIR /app
COPY package.json package-lock.json ./
# build_ca: an optional extra certificate authority, only for a builder behind
# a TLS-inspecting proxy (docker build --secret id=build_ca,src=ca.crt). It is
# mounted for this one step and never written into any layer of the image.
RUN --mount=type=secret,id=build_ca,required=false \
    if [ -s /run/secrets/build_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/build_ca; fi \
    && npm ci --no-audit --no-fund

FROM ${NODE_IMAGE} AS build
WORKDIR /app
ARG MARKX_API_ORIGIN=http://api:8000
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    MARKX_NEXT_OUTPUT=standalone \
    MARKX_API_ORIGIN=${MARKX_API_ORIGIN}
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# D-112: COPY keeps each file's mode from the checkout, and a checkout made
# with a strict umask (077) has files only root can read; the server runs as
# uid 1000 and could not read its start scripts. Whatever the checkout's
# modes, what the runtime takes from here is readable by all and writable by
# nobody but root (the build's own output is group-writable otherwise).
RUN npm run build \
    && test -f .next/standalone/server.js \
    && chmod -R u=rwX,go=rX .next/standalone .next/static public deploy

FROM ${NODE_IMAGE} AS runtime
ARG MARKX_WEB_UID
ARG MARKX_WEB_GID
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
WORKDIR /app
# Root-owned and read-only to the server; only Next's cache folder is its own.
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
# MarkX's icon and its own picture for a link that is sent (D-141).
COPY --from=build /app/public ./public
COPY --from=build /app/deploy/check-env.mjs /app/deploy/media-origin.mjs /app/deploy/processes.mjs /app/deploy/start.mjs ./deploy/
RUN test "$(id -u node):$(id -g node)" = "${MARKX_WEB_UID}:${MARKX_WEB_GID}" \
    && mkdir -p .next/cache && chown node:node .next/cache
USER ${MARKX_WEB_UID}:${MARKX_WEB_GID}
EXPOSE 3000
HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=6 \
    CMD ["node", "-e", "fetch('http://127.0.0.1:3000/healthz').then(r => process.exit(r.ok ? 0 : 1), () => process.exit(1))"]
CMD ["node", "deploy/start.mjs"]
