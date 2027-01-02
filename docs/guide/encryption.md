# Encryption

Where HoardStuff encrypts or signs something, what it uses, and whether that also holds against a quantum computer.

Such a computer can't do this yet. But what someone records today could be read once there is one, so what travels over the internet matters most. That part is done: between HoardStuff and any current browser it is post-quantum.

| What | How | Against a quantum computer |
| --- | --- | --- |
| [HoardStuff's own https](https.md) | TLS 1.3 only. Keys are agreed on with X25519MLKEM768, or X25519 with a browser that is too old for that | Yes, with Chrome and Edge 131, Firefox 132, Safari 26 or newer |
| The [examples with a proxy](internet.md) | The same: each proxy is set to TLS 1.3 only | Yes, with the same browsers |
| What HoardStuff asks of other services, and email | The best that the other side can: TLS 1.3 with X25519MLKEM768, down to TLS 1.2 | If the other side can |
| The certificate that proves your server's name | Elliptic curves (P-256) from Let's Encrypt, or your own | Not yet. Let's Encrypt is [working on it](https://letsencrypt.org/2026/06/03/pq-certs.html). A certificate can't be forged afterwards to read what was recorded before |
| [Passkeys](signing-in.md) | ML-DSA if the device or password manager can, or else elliptic curves | With those that can. So far that is a few password managers, such as 1Password and Dashlane. A passkey you have stays as it is: add a new one to change |
| Passwords | Kept as a hash (scrypt), which can't be turned back | Yes, if the password is long |
| Authenticator codes, sessions, links in emails, tokens for programs | Random numbers, and hashes of them (SHA-256; SHA-1 in authenticator codes, which is what the apps know and safe in that use) | Yes |
| [A backup locked with a password](upkeep.md#backups) | The age format: scrypt and ChaCha20-Poly1305 | Yes, if the password is long |
| [What comes from the marketplace](marketplace.md) | Signed twice, with Ed25519 and ML-DSA-65 | Yes, with both |
| [Signing in elsewhere](single-sign-on.md) | What that service signs with: RSA, elliptic curves or ML-DSA | With ML-DSA, which [Authelia](https://www.authelia.com/overview/security/post-quantum-cryptography/) has since version 4.39.21 |

## What isn't encrypted

- **The data folder and the database.** Whoever can read your server's disk can read your collections, the keys of services and linked accounts, and the keys of authenticator apps. HoardStuff needs all of these by itself after a restart, so a key for them would lie right beside them. Encrypt the server's disk if it could be stolen, and lock backups you keep elsewhere.
- **Http.** Port 8000 is for your proxy and for a first look at home. Use https for everything else.

## A database on another machine

Inside one Compose file, as in our examples, what goes between HoardStuff and its database never leaves the server. If yours is on another machine, have that connection encrypted and checked. Mount the certificate of the authority that signed the database's own, and add it to the address:

```sh
# PostgreSQL
HOARDSTUFF_DATABASE_URL=postgres://user:password@db.example.org/hoardstuff?sslmode=verify-full&sslrootcert=/certs/ca.pem
# MariaDB
HOARDSTUFF_DATABASE_URL=mariadb://user:password@db.example.org/hoardstuff?ssl_ca=/certs/ca.pem&ssl_verify_identity=true
# Redis or Valkey
HOARDSTUFF_REDIS_URL=rediss://cache.example.org:6379
```

PostgreSQL only takes the post-quantum way if you allow it, with PostgreSQL 18 and OpenSSL 3.5 or newer: put `ssl_groups = 'X25519MLKEM768:X25519:prime256v1'` in `postgresql.conf`.

## See for yourself

In Chrome, open the developer tools on a page of your server, and choose **Privacy and security**. The connection should say `TLS 1.3` and `X25519MLKEM768`. Behind a proxy, this shows what the proxy does.
