# syntax=docker/dockerfile:1

FROM node:24-slim AS deps

WORKDIR /app

COPY package.json pnpm-lock.yaml ./
RUN npm install -g pnpm \
    && pnpm install --frozen-lockfile


FROM deps AS dev

COPY . .

EXPOSE 5173

CMD ["pnpm", "run", "dev", "--host", "0.0.0.0"]


FROM deps AS builder

ARG VITE_API_BASE_URL=/api
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}

COPY . .

RUN pnpm run build


FROM caddy:2-alpine AS production

COPY --from=builder /app/dist /srv

EXPOSE 80 443 443/udp
