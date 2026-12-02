FROM nginx:1.25.3

RUN rm -rf /etc/nginx/conf.d/* /etc/nginx/nginx.conf \
    && mkdir -p /etc/nginx/certs

COPY nginx.conf /etc/nginx/nginx.conf
COPY exchange.conf /etc/nginx/conf.d/exchange.conf
