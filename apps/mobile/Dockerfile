# The web app as plain files, served by Caddy. What Caddy does with them is in infra/server/Caddyfile.
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
ARG SUPABASE_URL SUPABASE_PUBLISHABLE_KEY
# Empty: the API is at the same address as the app.
RUN EXPO_PUBLIC_API_URL= npx expo export --platform web --output-dir dist

FROM caddy:2-alpine
COPY --from=build /app/dist /srv
