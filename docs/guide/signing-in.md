# Signing in

## Accounts

Whoever runs the server adds people under **People → Accounts on this server**, and each gets a link to choose their own password. With [email set up](settings.md#email), HoardStuff sends it. Without, whoever runs the server copies the link and passes it on. It works once, for three days.

A small child doesn't need an account to have things of their own: see [Children, and others who don't sign in](sharing.md#children-and-others-who-dont-sign-in).

## Your email address

Every account that someone signs in with has an email address, so that you can get back in when you forget your password. If your account is from before that, HoardStuff asks for one the next time you open it.

Open the link that HoardStuff sends there to confirm the address. From then on:

- You can sign in with it instead of your username.
- You can get a new password by yourself.
- You get an email when your password, address, authenticator app or passkeys are changed, in case it wasn't you.

It is also where [the emails you choose](#emails-you-get) go. Only you and those who run the server see it. An address that isn't confirmed can't do any of this, because it might have a typing mistake in it and be someone else's. You can use HoardStuff all the same, and the home page reminds you. An invitation that came by email confirms the address when you open it, and so does [signing in with another account](#sign-in-with-another-account) that has the same address and says it is checked.

Change your address under **Your account → Your email address**. The old one keeps working until the new one is confirmed. An address can be confirmed for one account only. If a child has none, many mail services deliver `you+child@example.org` to `you@example.org`, so that can be theirs.

This needs a server that can [send email](settings.md#email). Until then, your address is kept, and you can confirm it once email is set up.

## Emails you get

**Your account → Emails you get** lists what HoardStuff can write to you about: [loans and requests to borrow](lending.md#get-an-email-about-it), and being asked to join a family or added to a group. All are on until you turn them off, and everything in them is on your first page or under **Loans** and **People** too. You always get the emails about how you sign in.

## Forgot your password?

Choose **Forgot your password?** on the sign-in page, and give your username or address. A link to choose a new one goes to your confirmed address, and works once, for an hour. The page says the same whoever you ask for, so strangers can't find out who has an account.

Without a confirmed address, ask whoever runs the server. Under **People → Accounts on this server** they can press **Email a password link**, or **Password link** to pass one on themselves. Your old password keeps working until you use the link.

A new password never turns off two-step sign-in. It does sign you out everywhere else.

## Sign in with another account

If whoever runs the server has set it up, you can sign in with your account at Authentik, a service like it, or Google. Link it under **Your account → Sign in with another account**. [Sign in with Authentik and others](single-sign-on.md) has the details.

## Wrong passwords

HoardStuff makes whoever guesses wait 15 minutes: after 10 wrong passwords for one name, or 40 for any names, from one address. After 100 for one name from anywhere, that person can only sign in from an address where they are signed in already, or with a passkey.

Changing how you sign in asks for your password or passkey again if you signed in more than 15 minutes ago. So does the page for accounts, for those who run the server.

## Two-step sign-in

Under **Your account**, add an authenticator app, a passkey or both. From then on your password alone doesn't let anyone in.

- **An authenticator app** shows a new code every 30 seconds, which you type after your password. It works everywhere, but the server's clock has to be right.
- **A passkey** signs you in by itself, with your fingerprint, face, device PIN or a security key. Passkeys need HoardStuff open at a name with https, such as `https://hoard.example.org`, or at `localhost`. Browsers don't allow them over plain http or at a bare IP address, and each one only works at the name it was made for.

You also get recovery codes. Each signs you in once, for when your phone is lost. Print them or keep them in a password manager, because they are shown only once.

Whoever runs the server can make it a must, for everyone or for those who help run it, under **Server settings → Who has to use two-step sign-in**. People without it are then asked to add an authenticator app or a passkey before they can go on. The exception is who comes from [a service that asks for the second step itself](single-sign-on.md#two-step-sign-in).

## Password managers

A password manager, such as 1Password, is asked to help only where you sign in or change how you do: signing in, making an account, and the pages for your password, email address and second step. HoardStuff asks 1Password, Bitwarden, LastPass and Dashlane to leave every other box alone, such as those for searching. They decide themselves whether to listen, and others may still offer to fill something in.

## Other programs

A token lets a program in as you, such as Home Assistant or a script. [Your own programs](api.md) says how to make one. An app can also ask you itself: it opens a page of HoardStuff where you sign in and say yes, and never sees your password. Your account lists the ones there are, with when and from where each was last used, and you can remove them there.

## Where you're signed in

**Your account** lists every browser and device you are signed in with, when each was last used and from which address. Sign out one of them, or everywhere else at once. If you don't recognise one, sign it out and change your password. Changing your password also signs out every other device, and one you haven't used for 60 days is signed out by itself. Only you see this list.

Signing out also deletes the [offline copy](phone.md) in that browser. A device you sign out from here deletes its copy the next time it reaches the server.

## Delete your account

**Your account → Delete your account** removes you and everything that is yours, straight away and for good. If you signed in more than a quarter of an hour ago, it asks for your password or passkey first. [Export your things](export.md) before you start if you want to keep them.

- **Your own collections** go, with their pictures and files, and so do your things in other people's collections, your ratings and reviews, the places only you can see, your own keys and your linked accounts. What you have in [the bin](removing.md), and what you sold, gave away or lost, goes at once too.
- **In a family**, you choose for each shared collection whether your things go too, or stay and become someone else's in the family. What you paid and your notes stay with them. Where a thing was is only kept if it is one of the family's places.
- **A collection of yours that also holds other people's things**, or things that belong to all of you, isn't deleted. It goes to someone who has things in it or can add to it, and first of all to someone who can already change everything in it. The page says who.
- **A family or group that only you manage** gets a new manager. With more than one other person in it, you choose who.
- **What you have borrowed** and not given back stays on its owner's [Loans page](lending.md), with your name.
- **What you added to other people's things**, such as a picture or a file, stays without your name. So do types you made that someone else uses.

If you are the only one who runs the server and others have accounts, let someone else run it first, under **People**. If nobody else has an account, whoever can read the setup code in the container's log can make the first one again.

Backups keep what was in them: see [Updates and backups](upkeep.md). At services you linked, take away HoardStuff's access in your account there.

## Locked out?

If you lost your phone and your recovery codes, whoever runs the server can turn off two-step sign-in for you under **People**. If that is you, run this next to your Compose file, then sign in with your password:

```sh
docker compose exec hoardstuff python3 entrypoint.py two_step_off <username>
```

If you run the server and forgot your password too, this asks for a new one. Write the username in lower case:

```sh
docker compose exec hoardstuff python3 entrypoint.py changepassword <username>
```
