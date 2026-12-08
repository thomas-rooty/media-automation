# Seerr, built from an official release tag with the patches in ./patches.
#
# The build stages follow Seerr's own Dockerfile for that release
# (https://github.com/seerr-team/seerr/blob/<tag>/Dockerfile). To upgrade,
# change SEERR_VERSION in .env, check that the patches still apply and that
# the upstream Dockerfile did not change, then: docker compose build seerr

ARG NODE_IMAGE=node:22.23.5-alpine3.23@sha256:6868d4695b947ee120bffaa463fecd68cde370d7bfec92955e7c8ac576b4f475

# --- Source: the release tag + our patches -----------------------------------
FROM ${NODE_IMAGE} AS source
ARG SEERR_VERSION=v3.5.2
RUN apk add --no-cache git \
  && git clone --depth 1 --branch "${SEERR_VERSION}" https://github.com/seerr-team/seerr.git /src
COPY patches/ /patches/
RUN cd /src && for p in /patches/*.patch; do echo "Applying $p"; git apply --verbose "$p"; done

# --- Below: same stages as upstream ------------------------------------------
FROM ${NODE_IMAGE} AS base
ARG TARGETPLATFORM
ENV TARGETPLATFORM=${TARGETPLATFORM:-linux/amd64}

ENV PNPM_HOME="/pnpm"
ENV PATH="$PNPM_HOME:$PATH"
RUN corepack enable

COPY --from=source /src ./app
WORKDIR /app

FROM base AS prod-deps

RUN --mount=type=cache,id=pnpm,target=/pnpm/store CI=true pnpm install --prod --frozen-lockfile

# Remove large native modules for linux-x64-gnu platform (alpine is musl-based)
RUN du -shL ./node_modules/.pnpm/* | grep '[0-9]M.*' | grep 'linux-x64-gnu@' | awk '{print $2}' | xargs rm -rf

FROM base AS build

ARG SEERR_VERSION=v3.5.2
ENV COMMIT_TAG=${SEERR_VERSION}

RUN \
  case "${TARGETPLATFORM}" in \
  'linux/arm64' | 'linux/arm/v7') \
  apk update && \
  apk add --no-cache python3 make g++ gcc libc6-compat bash && \
  npm install --global node-gyp \
  ;; \
  esac

RUN --mount=type=cache,id=pnpm,target=/pnpm/store CYPRESS_INSTALL_BINARY=0 pnpm install --frozen-lockfile

RUN pnpm build

FROM ${NODE_IMAGE}
ARG SEERR_VERSION=v3.5.2
ENV NODE_ENV=production
ENV COMMIT_TAG=${SEERR_VERSION}

RUN apk add --no-cache tzdata

USER node:node

WORKDIR /app

COPY --chown=node:node --from=source --exclude=src --exclude=server /src/ .
COPY --chown=node:node --from=prod-deps \
  --exclude=.pnpm/@next+swc-* \
  --exclude=.pnpm/@swc+core* \
  --exclude=.pnpm/ts-node@* \
  --exclude=.pnpm/typescript@* \
  --exclude=**/ace-builds/src-noconflict \
  --exclude=**/ace-builds/src \
  --exclude=**/ace-builds/src-min \
  --exclude=**/country-flag-icons/react \
  --exclude=**/country-flag-icons/string \
  --exclude=**/country-flag-icons/1x1 \
  --exclude=**/@heroicons/react/16 \
  --exclude=**/*.map \
  /app/node_modules ./node_modules
COPY --chown=node:node --from=build --exclude=cache --exclude=**/*.map /app/.next ./.next
COPY --chown=node:node --from=build /app/dist ./dist

RUN touch config/DOCKER && \
  echo "{\"commitTag\": \"${SEERR_VERSION}\"}" > committag.json

EXPOSE 5055

CMD [ "npm", "start" ]
