# The app for Android

It is the site itself in a window of its own (a "Trusted Web Activity"): the phone's own browser shows it, so there is nothing to keep in step and nothing to update when the site changes. Decided in D-204.

| What | Where it comes from |
| --- | --- |
| Name, colours, icon | `brand/make.py` writes them to `app/src/main/res/` |
| The address of the site | `MARKX_SITE` in `.github/workflows/outside-check.yml`, the one place where GitHub knows it |
| The name of the package | Given when it is built. It can never change once the app is in the store |
| The keys | A trial is signed with a key that is made for it and thrown away. The founder's own key never comes to GitHub: `infra/google-play/sign.sh` |

GitHub builds it: Actions, "The app", "Run workflow". On the phone and in the store: `docs/runbooks/google-play.md`.

A page of the site knows that it is in the app by the word `app` that `Launch.java` puts into the address (`apps/web/src/proxy.ts`): there no digital product is for sale.
