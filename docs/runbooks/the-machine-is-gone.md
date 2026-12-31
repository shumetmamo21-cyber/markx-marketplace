# The machine is gone

The site does not answer, and the server at Google is broken, deleted or does not start (D-198). You bring it back with your phone. Everything comes from Google's own stores: the settings, the newest version, and the
database up to the last minutes. The pictures and papers lie in those stores anyway and are never gone.

**How much is lost:** as a rule at most the last two and a half minutes before the loss (every change leaves the server within two minutes, and a few seconds for the way); when the store did not answer just before the loss, as much more as that lasted, and an alarm said so after 15 minutes. **How long it takes:** about 15 minutes on the new server, most of it the start of the newest version, and about 10 minutes of taps and waiting before it.

**What you need:** your phone; your Google account; the key that opens the backups. It is in Google's Secret Manager when you made step 3 of the visit to Google Cloud; else take your paper with the 17 groups.

## First look whether it is really gone (2 minutes)

1. Open the site on your phone, once over mobile data and once over Wi-Fi. Does only one of them fail? Then it is the network, and not the server.
2. If the site answers but something is wrong with it, stop here and call your architect: this page is for a machine that is gone.

## The way back

1. Open **https://shell.cloud.google.com** in your phone's browser and sign in with your Google account.
2. Copy this one line, paste it, press Enter:

```bash
cd ~ && echo "አንድ አፍታ / one moment" && rm -rf markx-visit && until curl -fsS --fail-early -m 10 --create-dirs --output-dir markx-visit --remote-name-all https://raw.githubusercontent.com/shumetmamo21-cyber/markx-marketplace/main/{infra/production/google_{visit{,_server},rescue}.py,brand/name.json}; do echo "አሁንም እየሞከርኩ ነው / still trying"; sleep 2; done && python3 markx-visit/google_rescue.py
```

3. It looks for the server. If it is only stopped or hangs, it offers to **start it again**: `y`. That costs nothing, and often everything is well after it. Then you are done.
4. If not, it looks for the key. If it is not in Secret Manager it asks for the 17 groups of your paper, one after the other; `b` goes one back.
5. **The old server**, if there is one: `y`. It is stopped, gets the name `markx-server-lost`, and gives its number to the new one. It is not deleted.
6. **The new server:** it says what it costs, as much as the old one. `y`.
7. Now wait. It says what it is doing. If your phone loses the connection the work goes on: paste the same line again, and it goes on from there.
8. At the end it says **which order is the last one that is there, and of what time.** Whoever ordered after that: the shops know it (they saw it in Telegram), or the buyer calls. Ask the shops once.
   - **What shops did with older orders in the last two minutes is gone too:** such an order waits for an answer again, or stands one step back. The shop does the step once more.
   - Every order that waits for an answer has its whole time again, counted from the moment when the new server runs. No order ends because the server was away.
   - **What staff did in the last two minutes** (a photo taken down, a shop paused) has to be done again.

## Afterwards

- **Tell your architect,** with the last lines that the screen showed.
- Buyers, shops and staff stay signed in. The address, the bot and the emails are the same.
- After a week, when everything has been right: in Google's page **Compute Engine**, **VM instances**, press `markx-server-lost`, then **Delete**. Until then its disk costs a few dollars a month.
- If the number of the server was not yours for good (step 6 of the visit to Google Cloud), the new server has another one. The site is then at a new address; if it has a name of its own, do step 6 of the visit once more: it leads the name to the new number.

## When it stops

Whatever it had changed is put back, or it says what stays; one line begins with `MARKX-VISIT`. Copy that line to your architect, and paste the long line again: everything can be done again.

| It says | What it means |
| --- | --- |
| `the_paper_is_wrong` | One of the 17 groups is not as it stands on the paper. Begin again |
| The new server lets nobody in | It can put that one away too and make another: `y`. Each one that was put away has a name of its own (`markx-server-lost`, `markx-server-lost-2`), and is never deleted by this |
| `not_everything_came_back` | The new server is there, and something on it did not end well. Paste the line again; if it stops at the same place, call your architect |

## For the architect

- `infra/production/google_rescue.py` runs in Cloud Shell, `infra/production/rescue.sh` as root on the new server. Its log: `/var/log/markx/rescue-….log`; what the founder saw: `/var/log/markx/rescue-now.txt`. Steps that are done are noted in `/var/lib/markx/rescue`.
- The recovery key goes to the new server for some minutes, through `ssh`, and lies in a place in its memory that is never swapped to the disk, until the database is back. That is the one time a server of ours has it. Whoever does not want that brings the database back on another machine: `python -m markx.backup bring-back` (`backup-and-restore.md`, "The last minutes").
- The new server has the label `markx=rescue` until everything is back. Then it is taken away, and the server is one as any other: this way helps a second time too.
- The new server is Ubuntu 24.04 with Docker from Ubuntu's own packages (`docker.io`, `docker-compose-v2`); the first one had Docker's own version 29.
- **Tried:** the whole way with a stand-in for Google, each of its calls failing once; and `rescue.sh` in the production rehearsal, with the real database, images and front door. **Never tried with the real Google.**
