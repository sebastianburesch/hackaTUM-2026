# syntax=docker/dockerfile:1.7
# Frontend image (Abschnitt 19.4): build the React app with the npm workspaces (design tokens, API client),
# serve it with nginx, which proxies /api to the api service (SSE without buffering). Build context: repo root.
ARG NODE_IMAGE=node:22-bookworm-slim
ARG NGINX_IMAGE=nginx:1.27-alpine

FROM ${NODE_IMAGE} AS build
WORKDIR /repo
COPY package.json package-lock.json ./
COPY packages/design-tokens/package.json packages/design-tokens/
COPY packages/api-client/package.json packages/api-client/
COPY frontend/package.json frontend/
RUN npm ci --no-audit --no-fund --ignore-scripts
COPY packages/ packages/
COPY frontend/ frontend/
RUN npm run build -w @reposcope/design-tokens && npm run build -w @reposcope/frontend

FROM ${NGINX_IMAGE}
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /repo/frontend/dist /usr/share/nginx/html
# The MSW worker is only for `npm run dev:mock`; never ship it.
RUN rm -f /usr/share/nginx/html/mockServiceWorker.js
EXPOSE 80
