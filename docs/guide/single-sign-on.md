# Sign in with Authentik and others

If you run a sign-in service at home, such as Authentik, Authelia, Keycloak or Pocket ID, people can use their account there for HoardStuff too. Google works as well. Passwords, passkeys and everything else under [Signing in](signing-in.md) keep working beside it.

HoardStuff speaks OpenID Connect, so any service that does will do. It has been tried with Authentik 2026.11 and Authelia.

## What you need

- **HoardStuff at the address people use,** best with https. Google insists on it. See [HTTPS and proxies](https.md).
- **The service at an https address,** which both people's browsers and HoardStuff itself can reach. If its certificate comes from an authority of your own, see [below](#a-certificate-authority-of-your-own).

Open **Server settings → Signing in**. It shows the redirect address to give the service, which looks like `https://hoard.example.org/login/with/sso/back/`.

## Authentik

1. In the admin interface, go to **Applications → Applications** and choose **Create with Provider**.
2. Name it HoardStuff, with the slug `hoardstuff`, and choose **OAuth2/OpenID** as the kind of provider.
3. Leave the client type at **Confidential**. Add the redirect address from HoardStuff, as **Strict**.
4. Choose a **Signing Key**, such as the self-signed certificate that Authentik comes with. Without one, HoardStuff refuses what Authentik says, because it can't be checked.
5. If not everyone may use HoardStuff, add bindings to the application that say who may.
6. Copy the client ID, the client secret and the **OpenID Configuration Issuer** to HoardStuff's page, and save.

## Authelia

Add a client to `identity_providers.oidc.clients`. Make the hash with `authelia crypto hash generate pbkdf2`, and give HoardStuff the secret itself.

```yaml
- client_id: hoardstuff
  client_name: HoardStuff
  client_secret: '$pbkdf2-sha512$…'
  authorization_policy: two_factor
  require_pkce: true
  pkce_challenge_method: S256
  redirect_uris: ['https://hoard.example.org/login/with/sso/back/']
  scopes: [openid, profile, email]
```

Its address for HoardStuff is that of Authelia itself, such as `https://auth.example.org`.

## Any other service

Make a confidential or “web” client for the authorization code flow, with the redirect address and the scopes `openid`, `profile` and `email`. HoardStuff wants the issuer, the client ID and the client secret. The service has to sign with a key pair (RS256, ES256 or similar), not with the secret.

## Google

Make a client under **Google Auth Platform → Clients** in the [Google Cloud console](https://console.cloud.google.com/auth/clients), of the kind **Web application**, with the redirect address that HoardStuff shows under **Google**. Copy the client ID and secret to HoardStuff. While the app there is in testing, add your family as test users.

Anyone at all has a Google account. So with Google people can only make a new account here if anyone may make one, which is a choice under **Server settings**.

## Who gets which account

An account at the service opens the HoardStuff account that its owner linked to it. HoardStuff never goes by a username or an email address, since those can be changed or taken by someone else.

- **You have an account here:** choose **Link** under **Your account → Sign in with another account**. Or press **Sign in with …** on the sign-in page, and sign in to your HoardStuff account once when it asks.
- **You were invited:** open the link you got, and choose the service instead of a password.
- **You are new:** with **Let people who sign in there make an account here** turned on, you pick a name and username and you're in. Otherwise ask whoever runs the server.

New accounts never run the server. Someone who does can change that under **People**.

You can link several accounts, and unlink them. Your last way in can't be removed: choose a password or add a passkey first.

## Two-step sign-in

Someone who has [two-step sign-in](signing-in.md#two-step-sign-in) here is asked for it too when they come from a service. If your service asks for a second step itself, turn on **Leave the second step to it**. Then someone who comes from there doesn't need one here either, also if [this server makes it a must](signing-in.md#two-step-sign-in). That doesn't count for Google.

Changing how you sign in asks who you are if you signed in a while ago. Your own service can answer that by asking you again. Google can't, so use your password or passkey, unless you have neither here.

## Good to know

- **Blocking someone at the service** stops them from signing in with it, but doesn't end where they are signed in already. Block them under **People** too.
- **If the service is down,** passwords and passkeys still work. Keep a password for at least one person who runs HoardStuff. Someone without one can get it by [email](signing-in.md#forgot-your-password), or from whoever runs the server with **Password link**.
- **If the service gets another address,** its accounts have to be linked again.
- **A proxy that asks people to sign in first,** such as Traefik with Authentik's outpost, isn't needed. HoardStuff doesn't read who someone is from such a proxy's headers, and public links would stop working for people without an account.

### When HoardStuff can't reach the service

HoardStuff's container asks the service directly, so its name has to work from there. If you [keep it away from your home network](internet.md#keep-it-away-from-your-other-devices), a name that leads to your own server is closed off too. When both are behind the same Traefik, let the name lead to Traefik on the Docker network they share, in Traefik's Compose file:

```yaml
services:
  traefik:
    networks:
      traefik:
        aliases: [auth.example.org]
```

### A certificate authority of your own

If the service's certificate isn't from a public authority, mount your authority's certificate as a PEM file and name it with `HOARDSTUFF_SSO_CA_FILE`. HoardStuff then trusts only that one for these services, so it can't be used together with Google.
