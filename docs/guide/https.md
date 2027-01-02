# HTTPS and proxies

Browsers only allow [passkeys](signing-in.md) and a phone's camera over https, and without it passwords travel in the open. There are two ways to get it. If you already run a reverse proxy, use that; otherwise let HoardStuff do it. Before you let people in from outside your home, read [Safely on the internet](internet.md).

Whoever runs the server finds all of this under **Server settings → HTTPS and proxies**. Start with **The address people open** there, such as `https://hoard.example.org`.

## HoardStuff's own https

It speaks TLS 1.3 only, which every browser since 2020 knows, and [post-quantum encryption](encryption.md) with those that can. It answers on port 8443 of the container as soon as it has a certificate. To open it without a port in the address, give it the usual ones in your `.env` file and start the container again:

```sh
PORT=80
HTTPS_PORT=443
```

### A free certificate from Let's Encrypt

You need a name of your own that leads to your server, and port 80 of that name must reach HoardStuff from the internet, since Let's Encrypt looks there to check that the name is yours. On a home network that means forwarding port 80 on your router, and 443 too if people should get in from outside.

Press **Get a certificate**. It takes up to two minutes, and is renewed by itself long before it runs out. If something is in the way, the page says what Let's Encrypt ran into. HoardStuff tries again every 12 hours.

### Your own certificate

Upload the certificate and its key as PEM files, for example from your own certificate authority. This works without the internet. Upload a new one before it runs out.

If something else on your server renews the certificate, mount its files and name them with `HOARDSTUFF_CERT_FILE` and `HOARDSTUFF_KEY_FILE`. The user in `PUID` must be able to read them. A renewed file is used without a restart.

### Only https

Once the https address works, open this page there and tick **Send people who come over http to the https address**. If a certificate ever goes wrong, you can still get in at `http://localhost` on the server itself, with its port if that isn't 80, or start the container with `HOARDSTUFF_HTTPS_ONLY=false`.

## Behind a reverse proxy

Caddy, Traefik, Nginx Proxy Manager and others can do https for HoardStuff. Point the proxy at port 8000 and have it pass on the `Host`, `X-Forwarded-Proto` and `X-Forwarded-For` headers. Caddy, Traefik and Nginx Proxy Manager do so by themselves. Then set two things, in the browser or in the container:

```sh
HOARDSTUFF_URL=https://hoard.example.org
HOARDSTUFF_TRUSTED_PROXIES=172.18.0.5
```

- **The address** makes https and passkeys work. If you can't sign in through the proxy yet, set it in the container, or open HoardStuff without the proxy.
- **The proxies to trust** let HoardStuff see who a request is really from. Without it everyone seems to have the proxy's address. The page shows which address that is, so open it through the proxy and copy it from there.

HoardStuff ignores what anyone else says about where they come from, because those headers are easy to make up. So trust your proxy and nothing more: with a whole range such as `172.18.0.0/16`, everything in it is believed. When the proxy is on the same Docker network, also remove `ports:` from HoardStuff, so that nobody gets around the proxy.

## Who did what

The container's log always has who signed in, and every wrong password, with the address. Tick **Write every request to the container's log** to have every page in it too. Links that would let someone in are left out of those lines.

```sh
docker compose logs -f hoardstuff
```
