# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# havBeat web — multi-stage build producing a Next.js standalone server.
#
# No build argument here is a secret: `API_BASE_URL` and the auth cookie domain are read at
# *runtime* from the container environment, precisely so the image contains no deployment
# specifics and no credentials. The only NEXT_PUBLIC_ value is the app's own URL — genuinely
# build-time (Next.js inlines NEXT_PUBLIC_* at `next build`), so it's the one value that must
# come in as a build ARG rather than a runtime env var. Defaults to .env.example's own value,
# so a bare `docker build` (no --build-arg) still succeeds, matching web-ci.yml's build-only gate.
# ---------------------------------------------------------------------------

FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM node:22-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
ARG NEXT_PUBLIC_APP_URL=http://localhost:3000
ENV NEXT_PUBLIC_APP_URL=${NEXT_PUBLIC_APP_URL}
RUN npm run build

FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV PORT=3000
ENV HOSTNAME=0.0.0.0

RUN addgroup -g 1001 -S nodejs && adduser -S nextjs -u 1001

COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

USER nextjs
EXPOSE 3000

# The standalone bundle ships its own minimal server.
CMD ["node", "server.js"]
