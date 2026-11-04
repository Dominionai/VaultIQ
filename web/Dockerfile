# VaultIQ web image (Next.js standalone build).

# ---- Stage 1: install dependencies ---------------------------------------
FROM node:22-alpine AS deps

WORKDIR /app

COPY package.json package-lock.json ./

# "ci" installs exactly what package-lock.json says.
RUN npm ci --no-audit --no-fund


# ---- Stage 2: build -------------------------------------------------------
FROM node:22-alpine AS builder

WORKDIR /app

# NEXT_PUBLIC_* values are written into the JavaScript at build time, so the
# API address must be given here, not when the container starts. It must be
# an address the user's browser can reach (not a Docker-internal name).
ARG NEXT_PUBLIC_API_URL=http://localhost:8000
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL \
    NEXT_TELEMETRY_DISABLED=1

COPY --from=deps /app/node_modules ./node_modules
COPY . .

RUN mkdir -p public && npm run build


# ---- Stage 3: runtime -----------------------------------------------------
FROM node:22-alpine AS runtime

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0

WORKDIR /app

RUN addgroup -S -g 10001 vaultiq && adduser -S -u 10001 -G vaultiq vaultiq

# The standalone output contains only the files the server needs.
COPY --from=builder --chown=vaultiq:vaultiq /app/.next/standalone ./
COPY --from=builder --chown=vaultiq:vaultiq /app/.next/static ./.next/static
COPY --from=builder --chown=vaultiq:vaultiq /app/public ./public

USER vaultiq

EXPOSE 3000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD node -e "fetch('http://127.0.0.1:3000/login').then(r => process.exit(r.ok ? 0 : 1)).catch(() => process.exit(1))"

CMD ["node", "server.js"]
