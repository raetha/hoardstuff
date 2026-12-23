#!/usr/bin/env bash
# Smoke-test a built image: scripts/test_image.sh <image> sqlite|postgres|mariadb
#
# Starts it the way a new user would, makes sample collections, signs in, replaces the container
# and checks that everything is still there. It gets only the rights that the Compose examples
# give it. postgres and mariadb also run it with Valkey.
set -euo pipefail

image=${1:?usage: test_image.sh <image> sqlite|postgres|mariadb}
kind=${2:?usage: test_image.sh <image> sqlite|postgres|mariadb}
name="hoardstuff-test-$kind-$$"
work=$(mktemp -d)
options=()
rights=(--read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true
    --cap-add CHOWN --cap-add DAC_READ_SEARCH --cap-add SETGID --cap-add SETUID)

cleanup() {
    docker rm -fv "$name" "$name-db" "$name-cache" > /dev/null 2>&1 || true
    docker network rm "$name" > /dev/null 2>&1 || true
    docker volume rm "$name" > /dev/null 2>&1 || true
    rm -rf "$work"
}
trap cleanup EXIT
fail() {
    echo "FAILED ($kind): $1" >&2
    docker logs "$name" 2>&1 | tail -40 >&2
    exit 1
}

docker network create "$name" > /dev/null
case $kind in
    sqlite) ;;
    postgres)
        docker run -d --name "$name-db" --network "$name" -e POSTGRES_USER=hoard -e POSTGRES_PASSWORD=p@ss \
            -e POSTGRES_DB=hoard docker.io/postgres:18-alpine > /dev/null
        options+=(-e "HOARDSTUFF_DATABASE_URL=postgres://hoard:p%40ss@$name-db/hoard") ;;
    mariadb)
        docker run -d --name "$name-db" --network "$name" -e MARIADB_USER=hoard -e MARIADB_PASSWORD=p@ss \
            -e MARIADB_DATABASE=hoard -e MARIADB_RANDOM_ROOT_PASSWORD=1 docker.io/mariadb:11.8 > /dev/null
        options+=(-e "HOARDSTUFF_DATABASE_URL=mariadb://hoard:p%40ss@$name-db/hoard") ;;
    *) echo "unknown database: $kind" >&2; exit 1 ;;
esac
if [ "$kind" != sqlite ]; then
    docker run -d --name "$name-cache" --network "$name" docker.io/valkey/valkey:9-alpine > /dev/null
    options+=(-e "HOARDSTUFF_REDIS_URL=redis://$name-cache:6379" -e HOARDSTUFF_WORKERS=2)
fi

start() {
    docker rm -f "$name" > /dev/null 2>&1 || true
    docker run -d --name "$name" --network "$name" -p 127.0.0.1::8000 -v "$name:/data" \
        "${rights[@]}" ${options[@]+"${options[@]}"} "$image" > /dev/null
    address="http://$(docker port "$name" 8000/tcp | head -1)"
    for _ in $(seq 90); do
        if curl -fs "$address/health/" > /dev/null; then return 0; fi
        sleep 1
    done
    fail "it never answered"
}
page() { curl -sS -L -b "$work/jar" -c "$work/jar" "$@"; }
sign_in() {
    rm -f "$work/jar"
    page "$address/login/" > "$work/login"
    token=$(sed -n 's/.*name="csrfmiddlewaretoken" value="\([^"]*\)".*/\1/p' "$work/login" | head -1)
    page -d "csrfmiddlewaretoken=$token" -d username=robin -d password=look-around "$address/login/" > "$work/home"
}

start
page "$address/" | grep -F "set this up" > /dev/null || fail "no setup page on first start"
docker exec "$name" python3 entrypoint.py demo > /dev/null || fail "the sample collections could not be made"
sign_in
grep -F "Our music" "$work/home" > /dev/null || fail "the shelves don't show"
style=$(sed -n 's/.*href="\(\/static\/app[^"]*css\)".*/\1/p' "$work/home" | head -1)
curl -fsS "$address$style" > /dev/null || fail "the stylesheet is missing"

inside() { docker exec "$name" python3 -c "$1"; }
owner=$(inside 'import os; print(os.stat("/data/secret_key").st_uid)')
[ "$owner" = 1000 ] || fail "the data folder's files belong to user $owner"
status=$(inside 'print(open("/proc/1/status").read())')
grep -E "^Uid:[[:space:]]+1000[[:space:]]+1000" <<< "$status" > /dev/null || fail "it runs as root"
grep -E "^CapEff:[[:space:]]+0+$" <<< "$status" > /dev/null || fail "it kept some of root's rights"
for tool in sh busybox apk pip3 wget; do
    if inside "import shutil, sys; sys.exit(shutil.which('$tool') is None)"; then fail "the image has $tool"; fi
done

start
sign_in
grep -F "Our music" "$work/home" > /dev/null || fail "the collections were gone after a restart"

# As `user:` in Compose, with no rights at all
rights=(--read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true --user 1000:1000)
start
sign_in
grep -F "Our music" "$work/home" > /dev/null || fail "the collections don't show when it starts as another user"
echo "$kind OK"
