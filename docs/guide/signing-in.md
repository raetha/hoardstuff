# Signing in

## Accounts

Whoever runs the server adds people under **People → Accounts on this server**, and sends each a link to choose their own password. The same kind of link helps someone who forgot theirs. It works once, for three days.

## Wrong passwords

HoardStuff makes whoever guesses wait 15 minutes: after 10 wrong passwords for one name, or 40 for any names, from one address. After 100 for one name from anywhere, that person can only sign in from an address where they are signed in already, or with a passkey.

Changing how you sign in asks for your password or passkey again if you signed in more than 15 minutes ago. So does the page for accounts, for those who run the server.

## Two-step sign-in

Under **Your account**, add an authenticator app, a passkey or both. From then on your password alone doesn't let anyone in.

- **An authenticator app** shows a new code every 30 seconds, which you type after your password. It works everywhere, but the server's clock has to be right.
- **A passkey** signs you in by itself, with your fingerprint, face, device PIN or a security key. Passkeys need HoardStuff open at a name with https, such as `https://hoard.example.org`, or at `localhost`. Browsers don't allow them over plain http or at a bare IP address, and each one only works at the name it was made for.

You also get recovery codes. Each signs you in once, for when your phone is lost. Print them or keep them in a password manager, because they are shown only once.

Whoever runs the server can make it a must, for everyone or for those who help run it, under **Server settings → Who has to use two-step sign-in**. People without it are then asked to add an authenticator app or a passkey before they can go on.

## Where you're signed in

**Your account** lists every browser and device you are signed in with, when each was last used and from which address. Sign out one of them, or everywhere else at once. If you don't recognise one, sign it out and change your password. Changing your password also signs out every other device, and one you haven't used for 60 days is signed out by itself. Only you see this list.

## Delete your account

**Your account → Delete your account** removes you and everything that is yours, straight away and for good. If you signed in more than a quarter of an hour ago, it asks for your password or passkey first. [Export your things](export.md) before you start if you want to keep them.

- **Your own collections** go, with their pictures, and so do your things in other people's collections, your ratings and reviews, the places only you can see, your lookup keys and your linked accounts.
- **In a family**, you choose for each shared collection whether your things go too, or stay and become someone else's in the family. What you paid and your notes stay with them. Where a thing was is only kept if it is one of the family's places.
- **A collection of yours that also holds other people's things**, or things that belong to all of you, isn't deleted. It goes to someone who has things in it or can add to it, and first of all to someone who can already change everything in it. The page says who.
- **A family or group that only you manage** gets a new manager. With more than one other person in it, you choose who.
- **What you have borrowed** and not given back stays on its owner's [Loans page](lending.md), with your name.
- **What you added to other people's things**, such as a picture, stays without your name. So do types you made that someone else uses.

If you are the only one who runs the server and others have accounts, let someone else run it first, under **People**. If nobody else has an account, whoever can read the setup code in the container's log can make the first one again.

Backups keep what was in them: see [Updates and backups](upkeep.md). At services you linked, take away HoardStuff's access in your account there.

## Locked out?

Whoever runs the server can turn off two-step sign-in for someone under **People**. If that is you, run this next to your Compose file, then sign in with your password:

```sh
docker compose exec hoardstuff python3 entrypoint.py two_step_off <username>
```
