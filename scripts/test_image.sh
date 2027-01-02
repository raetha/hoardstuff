#!/usr/bin/env bash
# Smoke-test a built image: scripts/test_image.sh <image> sqlite|postgres|mariadb
#
# Starts it the way a new user would, makes sample collections, signs in, replaces the container
# and checks that everything is still there, also after putting a backup back, with the command and in the browser. It gets only the rights
# that the Compose examples give it. postgres and mariadb also run it with Valkey, and go through the
# setup steps of a new server. sqlite also has it get a certificate from Pebble, Let's Encrypt's own
# test server, and serve https with it.
set -euo pipefail

image=${1:?usage: test_image.sh <image> sqlite|postgres|mariadb}
kind=${2:?usage: test_image.sh <image> sqlite|postgres|mariadb}
name="hoardstuff-test-$kind-$$"
work=$(mktemp -d)
options=()
rights=(--read-only --tmpfs /tmp:size=512m,noexec,nosuid,nodev --pids-limit 200 --cap-drop ALL --security-opt no-new-privileges:true
    --cap-add CHOWN --cap-add DAC_READ_SEARCH --cap-add SETGID --cap-add SETUID)

cleanup() {
    docker rm -fv "$name" "$name-new" "$name-db" "$name-cache" "$name-acme" > /dev/null 2>&1 || true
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
            -e MARIADB_DATABASE=hoard -e MARIADB_ROOT_PASSWORD=r@ot docker.io/mariadb:11.8 > /dev/null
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
sign_in() { # sign_in [<who>]
    rm -f "$work/jar"
    page "$address/login/" > "$work/login"
    token=$(sed -n 's/.*name="csrfmiddlewaretoken" value="\([^"]*\)".*/\1/p' "$work/login" | head -1)
    page -d "csrfmiddlewaretoken=$token" -d "username=${1:-robin}" -d password=look-around "$address/login/" > "$work/home"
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

docker exec "$name" python3 entrypoint.py shell -v0 -c \
    "from hoardstuff.numbers import np; np.ones((9, 9)) @ np.ones((9, 9))" || fail "it can't calculate with pictures"
docker exec "$name" python3 entrypoint.py shell -v0 -c \
    "from PIL import Image; from hoardstuff.inventory import edges; edges.find(Image.effect_noise((300, 400), 90).convert('RGB'))" \
    || fail "it can't look for a spine in a photo"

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

# The same from the browser: download it with a password, lose everything, send it back and say yes.
sign_in alex
token() { sed -n 's/.*name="csrfmiddlewaretoken" value="\([^"]*\)".*/\1/p' "$work/page" | head -1; }
page "$address/settings/backups/" > "$work/page"
page -d "csrfmiddlewaretoken=$(token)" --data-urlencode "password=four random words" --data-urlencode "again=four random words" \
    "$address/settings/backups/$backup/" > "$work/backup.age"
head -c 21 "$work/backup.age" | grep -Fx "age-encryption.org/v1" > /dev/null || fail "the download isn't locked"
docker exec "$name" python3 entrypoint.py shell -v0 -c \
    'from hoardstuff.inventory.models import Collection; Collection.objects.all().delete()' > /dev/null
began=$(docker inspect -f '{{.State.StartedAt}}' "$name")
page -F "csrfmiddlewaretoken=$(token)" -F "file=@$work/backup.age" "$address/settings/backups/send/" > "$work/page"
grep -F "This backup is locked" "$work/page" > /dev/null || fail "the locked backup didn't arrive"
page -d "csrfmiddlewaretoken=$(token)" --data-urlencode "password=four random words" "$address/settings/backups/restore/" > "$work/page"
for _ in $(seq 60); do
    if ! grep -F 'http-equiv="refresh"' "$work/page" > /dev/null; then break; fi
    sleep 1
    page "$address/settings/backups/restore/" > "$work/page"
done
key=$(sed -n 's/.*name="key" value="\([^"]*\)".*/\1/p' "$work/page")
[ -n "$key" ] || { cat "$work/page"; fail "the backup wasn't made ready"; }
page -d "csrfmiddlewaretoken=$(token)" -d "key=$key" -d sure=1 "$address/settings/backups/restore/" > "$work/page"
grep -F "stops for a moment" "$work/page" > /dev/null || fail "it didn't start to put the backup back"
for _ in $(seq 120); do
    sleep 1
    status=$(curl -s -o "$work/page" -w '%{http_code}' "$address/login/" || true)
    if [ "$status" = 200 ]; then break; fi
done
[ "$status" = 200 ] || fail "it didn't come back after the backup"
docker logs "$name" 2>&1 | grep -F "The backup is put back" > /dev/null || fail "the backup wasn't put back"
page "$address/settings/backups/" | grep -F "The backup is put back" > /dev/null && fail "nobody was signed out"
sign_in alex
grep -F "Our music" "$work/home" > /dev/null || fail "the collections didn't come back from the browser's backup"
page "$address/settings/backups/" | grep -F "What was here before is in the backup of" > /dev/null || fail "it doesn't say how it went"
[ "$(docker inspect -f '{{.State.StartedAt}}' "$name")" = "$began" ] || fail "the container stopped on the way"
if docker exec "$name" python3 -c 'import glob, sys; sys.exit(not glob.glob("/data/.restoring-[asu]*") + glob.glob("/data/.restoring"))'; then
    fail "something is left of putting it back"
fi

# Another new server, whose setup steps make a database on the same database server.
if [ "$kind" != sqlite ]; then
    docker run -d --name "$name-new" --network "$name" -p 127.0.0.1::8000 -v /data "${rights[@]}" "$image" > /dev/null
    address="http://$(docker port "$name-new" 8000/tcp | head -1)"
    for _ in $(seq 60); do
        if curl -fs "$address/health/" > /dev/null; then break; fi
        sleep 1
    done
    rm -f "$work/jar"
    answer() { # answer <page> <what to send>...: opens a step, waiting while HoardStuff starts again, and fills it in
        local where=$1 token
        shift
        for _ in $(seq 60); do
            page "$address$where" > "$work/step"
            if ! grep -F 'http-equiv="refresh"' "$work/step" > /dev/null; then break; fi
            sleep 1
        done
        token=$(sed -n 's/.*name="csrfmiddlewaretoken" value="\([^"]*\)".*/\1/p' "$work/step" | head -1)
        page -d "csrfmiddlewaretoken=$token" "$@" "$address$where" > "$work/step"
    }
    page "$address/" > /dev/null
    code=$(docker logs "$name-new" 2>&1 | sed -n 's/.*The setup code for it is //p' | tail -1)
    case $kind in
        postgres) admin=(-d port=5432 -d admin=hoard --data-urlencode admin_password=p@ss) ;;
        mariadb) admin=(-d port=3306 -d admin=root --data-urlencode admin_password=r@ot) ;;
    esac
    answer /setup/ -d "code=$code"
    answer "/setup/database/$kind/" -d way=make -d "host=$name-db" -d name=made_here "${admin[@]}"
    answer /setup/server/ -d site_name=Attic -d time_zone=Asia/Tokyo -d hours=12
    answer /setup/account/ -d name=Alex -d username=alex -d address=alex@example.org -d password=look-around
    grep -F "HoardStuff is ready" "$work/step" > /dev/null || { docker logs "$name-new" >&2; fail "the setup steps don't work"; }
    docker restart "$name-new" > /dev/null
    docker exec "$name-new" python3 entrypoint.py shell -v0 -c \
        'from django.db import connection as c; from hoardstuff.accounts.models import User; print(c.settings_dict["NAME"], User.objects.get())' \
        > "$work/used"
    grep -Fx "made_here Alex" "$work/used" > /dev/null || fail "the database that was chosen isn't used"
fi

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
    agreed=$(inside 'import socket, ssl; c = ssl._create_unverified_context(); s = c.wrap_socket(socket.create_connection(("127.0.0.1", 8443))); print(s.version(), s.group())')
    [ "$agreed" = "TLSv1.3 X25519MLKEM768" ] || fail "https isn't post-quantum: $agreed"
    inside 'from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey as K; K.generate().sign(b"x")' ||
        fail "it can't check post-quantum signatures"
    options=()
fi

# As `user:` in Compose, with no rights at all
rights=(--read-only --tmpfs /tmp:size=512m,noexec,nosuid,nodev --pids-limit 200 --cap-drop ALL --security-opt no-new-privileges:true --user 1000:1000)
start
sign_in
grep -F "Our music" "$work/home" > /dev/null || fail "the collections don't show when it starts as another user"
echo "$kind OK"
