#!/bin/sh
# Keeps the containers of these examples away from your home network and from the server itself.
# If someone ever breaks into HoardStuff or the proxy, they can't go on to your other devices.
# The containers can still reach the internet, and look up names (port 53).
#
# For Linux with Docker Engine. Run it as root after Docker has started, on every start of the
# server: keep-in.service does that. Undo it with: keep-in.sh off
set -eu

bridge=br-hoard # the network's name in compose.yaml
home="10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 100.64.0.0/10"

rule() { iptables -w "$@"; }

# Take away what an earlier run set, so that this can run as often as you like
for from in DOCKER-USER INPUT; do
    while rule -D "$from" -i "$bridge" -j "HOARD-$from" 2> /dev/null; do :; done
    rule -F "HOARD-$from" 2> /dev/null || true
    rule -X "HOARD-$from" 2> /dev/null || true
done
if [ "${1:-}" = off ]; then exit; fi

if ! rule -n -L DOCKER-USER > /dev/null 2>&1; then
    echo "There is no DOCKER-USER chain. Is Docker running, and does it use iptables?" >&2
    exit 1
fi

for from in DOCKER-USER INPUT; do
    rule -N "HOARD-$from"
    # Answers to people who asked for something
    rule -A "HOARD-$from" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
    rule -A "HOARD-$from" -p udp --dport 53 -j RETURN
    rule -A "HOARD-$from" -p tcp --dport 53 -j RETURN
done
# To other machines: nothing in the home, but the proxy and HoardStuff may talk to each other
rule -A HOARD-DOCKER-USER -o "$bridge" -j RETURN
for network in $home; do
    rule -A HOARD-DOCKER-USER -d "$network" -j REJECT
done
# To the server itself: nothing
rule -A HOARD-INPUT -j REJECT

for from in DOCKER-USER INPUT; do
    rule -I "$from" -i "$bridge" -j "HOARD-$from"
done
echo "The containers on $bridge can't reach your home network any more."
