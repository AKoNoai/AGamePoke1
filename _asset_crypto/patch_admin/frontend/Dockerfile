FROM node:22-alpine AS build
WORKDIR /web
COPY patch_admin/frontend/package.json patch_admin/frontend/tsconfig.json patch_admin/frontend/vite.config.ts patch_admin/frontend/index.html patch_admin/frontend/play.html ./
COPY patch_admin/frontend/src ./src
RUN npm install && npm run build

FROM nginx:1.27-alpine
COPY patch_admin/deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist /usr/share/nginx/html
RUN mkdir -p /var/cache/nginx/pmac_cdn
EXPOSE 80
