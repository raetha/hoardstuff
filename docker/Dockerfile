FROM docker.io/python:3.14-alpine

LABEL maintainer="Raetha"

WORKDIR /app
COPY requirements.txt /app/

# CI passes a new value for every run, so that the fixes Alpine published since the base image
# was built come from its repositories and not from the build cache. pip isn't needed to run
# HoardStuff. Every dependency has a ready-made wheel, so no compiler is needed either.
ARG REFRESH=""
RUN apk upgrade --no-cache \
    && apk add --no-cache tzdata \
    && pip3 install --no-cache-dir --only-binary :all: -r requirements.txt \
    && pip3 uninstall -y --root-user-action=ignore pip \
    && rm -rf /usr/local/lib/python3*/ensurepip

COPY manage.py docker/entrypoint.py LICENSE.md /app/
COPY hoardstuff /app/hoardstuff

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    HOARDSTUFF_DATA_DIR=/data HOARDSTUFF_STATIC_ROOT=/app/staticfiles
# A throwaway key: collecting files needs one, and the real one is made on first start.
RUN HOARDSTUFF_SECRET_KEY=build python3 manage.py collectstatic --noinput -v0

VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python3", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8000/health/', timeout=4)"]

ARG BUILD_VERSION=""
ENV HOARDSTUFF_BUILD=$BUILD_VERSION

ENTRYPOINT ["python3", "/app/entrypoint.py"]
