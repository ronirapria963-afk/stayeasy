# Frontend image: nginx serving the static UI and proxying the APIs.
# nginx:alpine is small (~50 MB) and its entrypoint renders /etc/nginx/templates/*.template.
FROM nginx:alpine

# Default version label; Elastic Beanstalk overrides it via docker-compose environment.
# It must always be set, otherwise envsubst leaves ${APP_VERSION} in the config and nginx fails.
ENV APP_VERSION=dev

# Rendered by the image entrypoint to /etc/nginx/conf.d/default.conf (replacing the stock one).
COPY templates/default.conf.template /etc/nginx/templates/default.conf.template
COPY html/ /usr/share/nginx/html/

EXPOSE 80

# Container-level health: is nginx serving the UI? (wget is in busybox on alpine.)
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1/index.html || exit 1
