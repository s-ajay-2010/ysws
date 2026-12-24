# syntax=docker/dockerfile:1
FROM node:24-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build && npm prune --omit=dev

FROM node:24-slim
ENV NODE_ENV=production PORT=8000
WORKDIR /app
# Pruned to production dependencies; includes ysws.json and site/ when the
# builder generated them.
COPY --from=build --chown=node:node /app /app
USER node
EXPOSE 8000
# Migrations are idempotent; run them on every start.
CMD ["sh", "-c", "node dist/migrate.js && node dist/main.js"]
