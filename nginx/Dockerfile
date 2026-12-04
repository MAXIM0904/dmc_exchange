FROM nginx:1.30.8

RUN rm -rf /etc/nginx/conf.d/*
RUN mkdir -p /etc/nginx/certs


COPY ./nginx.conf /etc/nginx/nginx.conf
COPY ./site.conf /etc/nginx/conf.d/site.conf

COPY ./certs/domain_name.crt /etc/nginx/certs/domain_name.crt
COPY ./certs/domain_name.key /etc/nginx/certs/domain_name.key
