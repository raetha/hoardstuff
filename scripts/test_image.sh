#!/usr/bin/env bash
# Smoke-test a built image: scripts/test_image.sh <image> sqlite|postgres|mariadb
#
# Starts it the way a new user would, makes sample collections, signs in, replaces the container
# and checks that everything is still there, also after putting a backup back. It gets only the rights that the Compose examples
# give it. postgres and mariadb also run it with Valkey. sqlite also has it get a certificate from
# Pebble, Let's Encrypt's own test server, and serve https with it.
set -euo pipefail

image=${1:?usage: test_image.sh <image> sqlite|postgres|mariadb}
kind=${2:?usage: test_image.sh <image> sqlite|postgres|mariadb}
name="hoardstuff-test-$kind-$$"
work=$(mktemp -d)
options=()
rights=(--read-only --tmpfs /tmp:size=512m,noexec,nosuid,nodev --pids-limit 200 --cap-drop ALL --security-opt no-new-privileges:true
    --cap-add CHOWN --cap-add DAC_READ_SEARCH --cap-add SETGID --cap-add SETUID)

cleanup() {
    docker rm -fv "$name" "$name-db" "$name-cache" "$name-acme" > /dev/null 2>&1 || true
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
    docker run -d --name "$name" --network "$name" --network-alias hoard.test \
        -p 127.0.0.1::8000 -p 127.0.0.1::8443 -v "$name:/data" \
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
docker logs "$name" 2>&1 | grep -F "setup code" > /dev/null || fail "the log has no setup code"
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

docker exec "$name" python3 entrypoint.py backup > "$work/made" || fail "no backup could be made"
backup=$(sed -n 's/^Made \([^,]*\),.*/\1/p' "$work/made")
restore() {
    docker run --rm --network "$name" -v "$name:/data" "${rights[@]}" ${options[@]+"${options[@]}"} "$image" restore "$backup"
}
if restore > /dev/null 2>&1; then fail "a backup was put back while HoardStuff ran"; fi
docker exec "$name" python3 entrypoint.py flush --no-input > /dev/null
docker stop "$name" > /dev/null
restore > /dev/null || fail "the backup could not be put back"
start
sign_in
grep -F "Our music" "$work/home" > /dev/null || fail "the collections didn't come back from the backup"

if [ "$kind" = sqlite ]; then
    chmod 755 "$work"
    openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=acme -addext subjectAltName=DNS:acme \
        -keyout "$work/acme.key" -out "$work/acme.pem" 2> /dev/null
    chmod 644 "$work/acme.key"
    echo '{"pebble": {"listenAddress": "0.0.0.0:14000", "managementListenAddress": "0.0.0.0:15000", "httpPort": 8000,
        "tlsPort": 8443, "certificate": "/acme/acme.pem", "privateKey": "/acme/acme.key"}}' > "$work/acme.json"
    docker run -d --name "$name-acme" --network "$name" --network-alias acme -v "$work:/acme:ro" \
        -e PEBBLE_VA_NOSLEEP=1 "${PEBBLE_IMAGE:-ghcr.io/letsencrypt/pebble:2.10.3}" -config /acme/acme.json > /dev/null
    options=(-v "$work/acme.pem:/acme.pem:ro" -e REQUESTS_CA_BUNDLE=/acme.pem -e HOARDSTUFF_LETS_ENCRYPT=true
        -e HOARDSTUFF_ACME_DIRECTORY=https://acme:14000/dir -e HOARDSTUFF_URL=https://hoard.test)
    start
    secure=$(docker port "$name" 8443/tcp | head -1)
    for _ in $(seq 30); do
        if curl -fsk "https://$secure/login/" > "$work/login"; then break; fi
        sleep 1
    done
    grep -F "csrfmiddlewaretoken" "$work/login" > /dev/null || { docker logs "$name-acme" 2>&1 | tail; fail "no https"; }
    openssl s_client -connect "$secure" -servername hoard.test < /dev/null 2> /dev/null |
        openssl x509 -noout -ext subjectAltName | grep -F hoard.test > /dev/null || fail "the certificate is for another name"
    options=()
fi

# As `user:` in Compose, with no rights at all
rights=(--read-only --tmpfs /tmp:size=512m,noexec,nosuid,nodev --pids-limit 200 --cap-drop ALL --security-opt no-new-privileges:true --user 1000:1000)
start
sign_in
grep -F "Our music" "$work/home" > /dev/null || fail "the collections don't show when it starts as another user"
echo "$kind OK"
