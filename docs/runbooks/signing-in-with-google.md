# Signing in with Google: your taps (D-205)

For the founder, on a phone. **About 25 minutes, once, no money.** Do it after the day of the domain (`the-domain.md`) and after the version with D-205 is on the server. Until you do it nobody sees the button, and everything is as today.

You need: the site at its own domain; the Google account that MarkX is in; an email address that people may see (it stands on Google's page). Better first: your privacy notice and your terms are published, because Google asks for their addresses.

**How sure this is:** Google's own pages could not be opened from where this was written. The names of the buttons are those that Google's help pages gave in searches on 1 January 2027. If a button has another name today, take the one that means the same.

## 1. At Google (15 minutes)

`NAME` below is your domain, for example `abuvo.com`.

1. In your phone's browser open **https://console.cloud.google.com/auth/overview** and sign in. At the top choose the project that MarkX is in. (A phone may show it small: in the browser's menu take "Desktop site".)
2. Tap **Get started**. App name: the name of your marketplace. User support email: your address. **Next.**
3. Audience: **External**. **Next.** Contact: your address. **Next.** Agree, **Continue**, **Create**.
4. On the left tap **Branding**. Application home page: `https://NAME/en`. Privacy policy: `https://NAME/en/rules/privacy`. Terms: `https://NAME/en/rules/buyers`. Authorized domains: **Add domain**, `NAME`. **Save.** Leave the logo out for now: with a logo Google looks at everything first.
5. On the left tap **Data Access**. Nothing is added here: MarkX asks for name and email address alone.
6. On the left tap **Clients**, then **Create client**. Application type: **Web application**. Name: `site`.
7. Leave "Authorized JavaScript origins" empty. Under **Authorized redirect URIs** tap **Add URI** and type exactly `https://NAME/google`. No `www`, no `/` at the end.
8. Tap **Create**. Google shows two words: the **Client ID** (it ends in `.apps.googleusercontent.com`) and the **Client secret**. **Leave this page open:** Google shows the secret this one time only. If it is lost, make another one on the same page ("Add secret").
9. In another tab: on the left **Audience**, then **Publish app**, **Confirm**. It must say "In production".

## 2. The two words onto the server (5 minutes)

10. Open **https://shell.cloud.google.com** and paste the line of [one-visit-to-google-cloud.md](one-visit-to-google-cloud.md). Say `n` at each step until **8 / 8, Google**. There say `y`.
11. Paste the Client ID, Enter. Paste the Client secret, Enter; it is not shown.
12. The visit asks Google whether it knows the two words and the address. If it does not, nothing is changed and it says which of the two is wrong. If it does, the button is there some minutes later.

**Send the secret to nobody, and not to a session.**

## 3. Try it

13. Open `https://NAME/am/sign-in` in a private window of Chrome. "በGoogle ቀጥል" stands there. Tap it, choose an account of yours that MarkX does not know: MarkX must ask whether to make a new account. Do not make one; go back.
14. Sign in to your own test account with its password, open "Sign-in and security", "Google: see or change", and connect it. You are told of it in MarkX and by email.
15. Open the same address from a message in Telegram or TikTok: there the button must be missing.

## What people see at Google

Until Google has looked at your name ("brand verification") its page shows your domain in place of the name. Nothing else is missing. To have the name shown: **Branding**, **Verify branding**. Google then wants to see that the domain is yours (Search Console) and reads your home page, privacy notice and terms. How long that takes is UNKNOWN: Google speaks of minutes, or of people who look at it.

## Switching it off

In the staff area: "Settings", type `Google`, switch "Signing in with Google" off. Nobody comes in with Google from then on. Whoever has no password uses "Forgot password?" with their email address. Somebody whose address was never confirmed and who has ordered already gets no link there: you help them in the staff area ("Account recovery").

## When the address of the site changes

Add `https://NEWNAME/google` at step 7 beside the old one, and the new domain at step 4, **before** the site moves. Take the old ones away some weeks later. The two words stay the same.

## For an engineer

`MARKX_GOOGLE_CLIENT_ID` and `MARKX_GOOGLE_CLIENT_SECRET` in `/etc/markx/api.env`, both or none (`infra/production/env/api.env.example`), then `up -d api worker`. The rules stand at the top of `markx/accounts/google_sign_in.py`. A wrong secret or address is an error in the log: "google refused a sign-in", `ours: true`. Nobody at Google is told anything when somebody deletes their account here; whoever wants that takes the app away at myaccount.google.com.
