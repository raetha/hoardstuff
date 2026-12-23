# Signing in

## Accounts

Whoever runs the server adds people under **People → Accounts on this server**, and sends each a link to choose their own password. The same kind of link helps someone who forgot theirs. It works once, for three days.

## Two-step sign-in

Under **Your account**, add an authenticator app, a passkey or both. From then on your password alone doesn't let anyone in.

- **An authenticator app** shows a new code every 30 seconds, which you type after your password. It works everywhere, but the server's clock has to be right.
- **A passkey** signs you in by itself, with your fingerprint, face, device PIN or a security key. Passkeys need HoardStuff open at a name with https, such as `https://hoard.example.org`, or at `localhost`. Browsers don't allow them over plain http or at a bare IP address, and each one only works at the name it was made for.

You also get recovery codes. Each signs you in once, for when your phone is lost. Print them or keep them in a password manager, because they are shown only once.

## Locked out?

Whoever runs the server can turn off two-step sign-in for someone under **People**. If that is you, run this next to your Compose file, then sign in with your password:

```sh
docker compose exec hoardstuff python3 entrypoint.py two_step_off <username>
```
