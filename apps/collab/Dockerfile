# Build from the repository root:
#   docker build -f apps/collab/Dockerfile -t devasya-collab .
FROM node:22-alpine AS base
ENV PNPM_HOME=/pnpm
ENV PATH=$PNPM_HOME:$PATH
RUN corepack enable
WORKDIR /repo

FROM base AS build
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml tsconfig.base.json ./
COPY apps/collab/package.json apps/collab/package.json
# Other workspace manifests are not copied; the filter below installs only collab.
RUN pnpm install --frozen-lockfile --filter @devasya/collab...
COPY apps/collab apps/collab
RUN pnpm --filter @devasya/collab build \
 && pnpm --filter @devasya/collab deploy --prod --legacy /out

FROM node:22-alpine AS runtime
ENV NODE_ENV=production \
    COLLAB_HOST=0.0.0.0 \
    COLLAB_PORT=1234
WORKDIR /app
COPY --from=build --chown=node:node /out/node_modules ./node_modules
COPY --from=build --chown=node:node /repo/apps/collab/dist ./dist
COPY --from=build --chown=node:node /repo/apps/collab/package.json ./package.json
USER node
EXPOSE 1234
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s \
  CMD wget -qO- http://127.0.0.1:1234/health || exit 1
CMD ["node", "dist/index.js"]
