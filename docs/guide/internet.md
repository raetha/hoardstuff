# Safely on the internet

HoardStuff is built to be opened from anywhere. Still, anything on the internet is tried by strangers all day, and a mistake can lead them into the rest of your home. This page keeps the opening small, and keeps your other devices out of reach behind it.

## Do others need to get in?

If it's only you, or a few people whose phones you can set up, use a VPN such as WireGuard, Tailscale or the one in your router instead. Nobody else can even see that HoardStuff is there, and you can skip the rest of this page.

Go on if you want family and friends to just open an address, or to use [public links](sharing.md).

## What you'll have

A reverse proxy is the only thing your router lets in, on ports 80 and 443. It looks after https and passes visitors to HoardStuff, which can't be reached in any other way. A small firewall script then stops both from reaching the rest of your home.

There is a ready example for each of these. Pick the one you know, or Caddy if you know none of them:

| Example | Slows down password guessing | Good to know |
| --- | --- | --- |
| [Caddy](../../examples/internet/caddy) | Only HoardStuff's own limit | The least to set up |
| [Traefik](../../examples/internet/traefik) | Yes | Does without Docker's socket, which would hand over the whole server to whoever breaks into Traefik |
| [nginx](../../examples/internet/nginx) | Yes | Gets its certificate by itself, without certbot |

All three get a free certificate from Let's Encrypt and renew it, take TLS 1.3 only, with [post-quantum encryption](encryption.md) for browsers that can, throw away made-up addresses, hold back requests that never end, and refuse to let anyone make the first account from outside.

## Set it up

You need a Linux server with Docker, and a name such as `hoard.example.org` that leads to your home's public address. If that address changes now and then, use your router's dynamic DNS.

1. Copy the files of your example to a folder of their own, and [`.env.example`](../../examples/internet/.env.example) to `.env` beside them. Put your name in `DOMAIN`.
2. Start HoardStuff without the proxy: `docker compose up -d hoardstuff`. Make the first account **before you open anything on your router**, with `docker compose exec hoardstuff python3 entrypoint.py createsuperuser`. It asks for a username, a name, an email address and a password.
3. [Close off your home network](#keep-it-away-from-your-other-devices).
4. On your router, forward ports 80 and 443 to the server, and nothing else. Leave UPnP off if you can, since it lets any device open more.
5. Start the proxy with `docker compose up -d`, then open `https://` and your name. The certificate can take a minute. If it doesn't come, `docker compose logs proxy` says why.
6. Sign in and turn on [two-step sign-in](signing-in.md). Do this for every account that runs the server, and ask everyone else to.

At home the name may not open, because some routers can't send you back in. Then have your home's own name server, such as a Pi-hole, give the server's local address for it.

## Keep it away from your other devices

Containers can normally reach everything in your home: the router's page, the NAS, the printer. HoardStuff only needs the internet, so take the rest away. If someone ever broke in, they would be stuck there.

[`keep-in.sh`](../../examples/internet/keep-in.sh) does this for the examples above, and [`keep-in.service`](../../examples/internet/keep-in.service) runs it whenever Docker starts:

```sh
sudo install -m 755 keep-in.sh /usr/local/sbin/hoardstuff-keep-in
sudo install -m 644 keep-in.service /etc/systemd/system/hoardstuff-keep-in.service
sudo systemctl enable --now hoardstuff-keep-in
```

To see that it works, try to reach your router from the container, with its own address in place of `192.168.1.1`. This should say `Connection refused`:

```sh
docker compose exec hoardstuff python3 -c "import socket; socket.create_connection(('192.168.1.1', 80), 5)"
```

- Looking up names (port 53) is still allowed, since your router often does that.
- It's for Docker Engine on Linux, not Docker Desktop, and for home networks with the usual private IPv4 addresses.
- If your database runs on another machine at home, HoardStuff can't reach it any more. Run it in the same Compose file instead: from a [setup with a database](install.md#use-another-database), copy the services `db` and `valkey` and the network `data`, give `hoardstuff` the `HOARDSTUFF_DATABASE_URL`, `HOARDSTUFF_REDIS_URL` and `HOARDSTUFF_WORKERS` lines and `depends_on`, and add `data` to its networks. Don't add `default`, which the script doesn't close off.

Even better is to also give the server a network (VLAN) of its own on your router, such as a UniFi gateway, with a rule that stops it from starting connections to your other networks. That holds even if someone takes over the whole server.

## Without a proxy

HoardStuff can also be on the internet by itself, with [its own https](https.md#hoardstuffs-own-https). It looks after itself in these ways, with or without a proxy:

| Someone who | What happens |
| --- | --- |
| Opens hundreds of connections and never finishes what they ask, over http or https | They wait aside, and pages open as usual for everyone else |
| Sends or takes something large very slowly | Others go first. A real slow connection still gets there: it may take a second for every 20 kB it sends |
| Sends a huge file without an account | It's refused at once |
| Guesses passwords | They are stopped after 10 tries, for 15 minutes |
| Asks for whole pages as fast as they can, or from many computers at once | **Not covered.** HoardStuff answers in the order requests come in, so everyone waits. It gets going again when they stop |
| Sends more than your internet line can take | **Not covered,** and no program on your server can. Only a service in front of your home can, such as Cloudflare |

So **use a proxy when HoardStuff is on the internet.** The examples for Traefik and nginx also limit how much one address can ask for, all of them keep strangers away from `/setup`, and a hole in one program is then not the whole way in. A Cloudflare Tunnel also takes the flood on Cloudflare's side. On a home network, or through a VPN, you don't need one for this.

## If you already run a proxy

Everything above still counts. Check these in your own setup:

- **HoardStuff has no `ports:`.** Put it on a Docker network with the proxy. A port that Docker opens is open to all, even when a firewall such as `ufw` says it's closed.
- **[Trust](https.md#behind-a-reverse-proxy) the proxy's own address,** not a whole range. Give it a fixed one, as the examples do. Without this everyone seems to come from one address, so one stranger's wrong passwords can lock the whole family out for a while. The proxy must also replace or add to `X-Forwarded-For`, which the usual ones do.
- **Nobody can open `/setup` from outside.** Whoever makes the first account runs the server. The page asks for a code from the container's log, and this is a second lock on it.
- **Files up to 210 MB get through,** or imports and pictures fail. nginx allows 1 MB unless you set `client_max_body_size`. Only a [complete export](export.md#bring-an-export-back) that you bring back can be larger.
- **The proxy waits until a request is whole before it passes it on,** and limits how many one address can have open. HoardStuff can cope with those itself, but this way they never reach it. nginx waits by itself, Traefik needs its `buffering` middleware, and Caddy needs `request_buffers`.
- **The proxy takes TLS 1.3 only,** and is new enough for [post-quantum encryption](encryption.md): Traefik 3.5, Caddy 2.10, or nginx with OpenSSL 3.5. None of them needs a setting for the second.
- **The proxy sends HSTS,** which keeps browsers on https. HoardStuff doesn't.
- **Names you don't use get no answer,** so that people who try every address on the internet find nothing.
- **The proxy's own dashboard isn't on the internet.** For Traefik that is port 8080, and for Nginx Proxy Manager port 81.

### The Traefik you have

[This example](../../examples/internet/traefik-you-have) has only HoardStuff in it, with labels for a Traefik that finds its services through Docker. It does all that the example with its own Traefik does.

1. Give Traefik a fixed address on the network it shares with your services, so that HoardStuff can trust that address alone. Set `ipv4_address` for it in Traefik's own Compose file. On the network, set a `subnet`, and an `ip_range` that leaves the address out, or Docker may give it to something else.
2. Copy `compose.yaml` and [`.env.example`](../../examples/internet/.env.example) (as `.env`) to a folder of their own. Fill in `DOMAIN` and the lines that start with `TRAEFIK_`.
3. Start it with `docker compose up -d`, and make the first account with `docker compose exec hoardstuff python3 entrypoint.py createsuperuser`.
4. Have Traefik take TLS 1.3 only. Labels can't say that, so it goes in a file that Traefik reads (its `file` provider), and then counts for all your sites:

   ```yaml
   tls:
     options:
       default:
         minVersion: VersionTLS13
   ```
5. [Close off your home network](#keep-it-away-from-your-other-devices). HoardStuff's way out is a network of its own, so the script leaves Traefik and your other services as they are. HoardStuff can still reach what shares Traefik's network, so keep things there that ask for a password.

This Traefik most likely has Docker's socket, which gives whoever breaks into Traefik the whole server, even when it's mounted read-only. A socket proxy in between, which only lets Traefik look at containers, makes that much smaller.

### Nginx Proxy Manager

Make a proxy host that leads to `hoardstuff`, port `8000`, with **Force SSL** and **HSTS** on. Under **Advanced**, add `location /setup { return 403; }`. In its settings, have the default site give no response. We haven't tried this one ourselves.

### Cloudflare Tunnel

A tunnel needs no open port, and hides your home's address. In return, Cloudflare can read everything that passes, passwords included, and on its free plan files over 100 MB don't get through.

[This example](../../examples/internet/cloudflared) runs `cloudflared` beside HoardStuff:

1. Copy its `compose.yaml` and [`.env.example`](../../examples/internet/.env.example) (as `.env`) to a folder of their own. Set `DOMAIN`, and set `TUNNEL_TOKEN` to the token of a new tunnel.
2. Make the first account, as in [Set it up](#set-it-up), before you give the tunnel a name.
3. [Close off your home network](#keep-it-away-from-your-other-devices). `cloudflared` can then reach HoardStuff and nothing else in your home, whatever is set at Cloudflare.
4. At Cloudflare, lead your name to `http://hoardstuff:8000`, and start the rest with `docker compose up -d`.

Visitors reach Cloudflare and not your server, so TLS is set there: under **SSL/TLS → Edge Certificates**, set **Minimum TLS Version** to 1.3.

HoardStuff sees who visitors really are, since Cloudflare passes that on. If only a few people need to get in, put Cloudflare Access in front as well: strangers then don't even reach the sign-in page. Public links and linked accounts may need an exception there.

You can also lead a tunnel to your Traefik. Then Traefik has to believe `cloudflared`, with the address of that container in `forwardedHeaders.trustedIPs` of the entry point, or everyone seems to come from the tunnel. Even so, Traefik counts all of the tunnel's visitors as one when it slows down sign-ins.

We tried both ways with a stand-in for Cloudflare, not with a real tunnel.

## Keep it safe

- **Update often.** Look for a new HoardStuff and a new proxy every month, and more often if you hear of a hole. The examples name the proxy's exact version, so raise it in `compose.yaml`. See [Updates and backups](upkeep.md).
- **Keep a backup somewhere else,** that the server itself can't delete, and [lock it with a password](upkeep.md#backups), so that nobody can read or change it there.
- **Leave open sign-up off** in Server settings, unless you want strangers to make accounts. Turn public links off if nobody uses them.
- **Look at the log now and then.** Every sign-in and wrong password is in it, with the address: `docker compose logs hoardstuff`. HoardStuff stops someone at one address after 10 wrong passwords for an account, for 15 minutes. If you use fail2ban or CrowdSec, the line to look for is `Wrong password for 'name' from 203.0.113.7`.
