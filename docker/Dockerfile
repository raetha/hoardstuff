FROM docker.io/python:3.15-alpine AS build

WORKDIR /app
COPY requirements.txt /app/

# CI passes a new value for every run, so that the fixes Alpine published since the base image
# was built come from its repositories and not from the build cache. Every dependency has a
# ready-made wheel, so no compiler is needed.
ARG REFRESH=""
RUN apk upgrade --no-cache \
    && apk add --no-cache tzdata \
    && pip3 install --no-cache-dir --only-binary :all: -r requirements.txt

COPY manage.py docker/entrypoint.py LICENSE.md /app/
COPY hoardstuff /app/hoardstuff

# Translations are kept as text, and compiled here. This refuses one that lost a placeholder.
RUN apk add --no-cache --virtual compiler gettext \
    && HOARDSTUFF_SECRET_KEY=build HOARDSTUFF_DATA_DIR=/tmp PYTHONDONTWRITEBYTECODE=1 \
        python3 manage.py compilemessages -v0 \
    && apk del compiler

# A throwaway key: collecting files needs one, and the real one is made on first start.
RUN HOARDSTUFF_SECRET_KEY=build HOARDSTUFF_DATA_DIR=/tmp HOARDSTUFF_STATIC_ROOT=/app/staticfiles \
    PYTHONDONTWRITEBYTECODE=1 python3 manage.py collectstatic --noinput -v0

# HoardStuff only needs Python: whoever gets in through a hole finds no package installers, shell
# or download tools. The list of Alpine packages stays, for vulnerability scanners. The shell goes
# last, since it runs this.
RUN pip3 uninstall -y --root-user-action=ignore pip \
    && rm -rf /usr/local/lib/python3*/ensurepip /usr/local/lib/python3*/idlelib /usr/local/bin/idle* \
        /usr/local/bin/pydoc* /usr/local/bin/*-config /root/.cache /tmp/* \
        /sbin/apk /usr/sbin/apk /usr/bin/apk \
    && mkdir -p /data \
    && find / -xdev -type f -perm /6000 -exec chmod a-s {} + \
    && busybox --list-full | sed 's|^|/|' | xargs rm -f /usr/bin/ssl_client /bin/busybox

# Copied into an empty image, so that what was removed isn't in an earlier layer either.
FROM scratch

LABEL maintainer="Raetha"

COPY --from=build / /

WORKDIR /app

ENV PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    HOARDSTUFF_DATA_DIR=/data HOARDSTUFF_STATIC_ROOT=/app/staticfiles

VOLUME /data
EXPOSE 8000 8443

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python3", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8000/health/', timeout=4)"]

ARG BUILD_VERSION=""
ENV HOARDSTUFF_BUILD=$BUILD_VERSION

ENTRYPOINT ["python3", "/app/entrypoint.py"]
