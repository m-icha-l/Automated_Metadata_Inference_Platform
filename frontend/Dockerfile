FROM node:20-alpine AS build

WORKDIR /app
COPY package*.json ./
RUN npm ci

COPY . .
ARG VITE_API_BASE_URL=http://localhost:8000
ARG VITE_PORTAL_RETURN_URL=
ARG VITE_PORTAL_ALLOWED_ORIGINS=
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
ENV VITE_PORTAL_RETURN_URL=${VITE_PORTAL_RETURN_URL}
ENV VITE_PORTAL_ALLOWED_ORIGINS=${VITE_PORTAL_ALLOWED_ORIGINS}
RUN npm run build

FROM nginx:alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
COPY docker-entrypoint.d/40-diwa-config.sh /docker-entrypoint.d/40-diwa-config.sh
RUN chmod +x /docker-entrypoint.d/40-diwa-config.sh

EXPOSE 80
