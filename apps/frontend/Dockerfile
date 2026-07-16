# ── Build stage ──────────────────────────────────────────────────────────
FROM node:20-alpine AS build
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# Vite bakes VITE_* vars into the JS bundle at build time — they must be
# passed as build args (Railway: set as service Variables, they're
# forwarded to the Docker build automatically for services using this
# Dockerfile). See ../../docs/RAILWAY-DEPLOY.md.
ARG VITE_API_URL
ARG VITE_BACKEND_URL
ARG VITE_SLICER_API
ARG VITE_DFM_API
ENV VITE_API_URL=$VITE_API_URL \
    VITE_BACKEND_URL=$VITE_BACKEND_URL \
    VITE_SLICER_API=$VITE_SLICER_API \
    VITE_DFM_API=$VITE_DFM_API

RUN npm run build

# ── Serve stage ──────────────────────────────────────────────────────────
FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
