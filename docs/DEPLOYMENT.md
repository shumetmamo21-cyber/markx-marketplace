# Deploying MarkX

**Status on 2 December 2026: NOTHING IS DEPLOYED YET.** The founder's Google
Cloud server, markx-server, exists, with two of the three buckets MarkX
needs; MarkX has never run on it. Everything below is built and tested with
stand-ins only (D-111). **To launch it, read "Launching on the Google Cloud
server" next: one command, run by the architect.** The rest of this document
describes the deployment foundation (D-091) and what it still needs; see
"What is not done" at the end.

Read with: `docs/runbooks/` (the procedures), `infra/production/` (the
files), `docs/DECISIONS.md` D-091 (why it is built this way).

## Launching on the Google Cloud server (D-111)

**With a domain of its own** (D-197): `docs/runbooks/the-domain.md`. Until then, and after `deploy.sh domain none`, the site stands at the
address that is made of the server's number, as below.

**What exists** (the founder's facts; nothing in a Claude session can reach
it): Google Cloud project `project-4a51597a-225e-4707-8f3`, zone
`europe-west3-a`, server `markx-server` (e2-small: 2 GB of memory and 4 GB of
swap, Ubuntu 24.04, Docker 29 with Compose, the Google Cloud command-line
tools), fixed address 35.234.81.91, ports 80 and 443 open. Its own service
account can read and write `gs://markx-files-284929371615` and can only add
to and read `gs://markx-backups-284929371615`, which keeps every file for 44
days. The architect works on it as the `ubuntu` user, with sudo.

**The decisions it follows** (D-111): no domain, the address
**35-234-81-91.sslip.io** with a real Let's Encrypt certificate; the "are you
a person" check (Turnstile) **off** (PROVISIONAL P-111-1); files and backups
in **Google Cloud Storage** as the server's own account, **no key**; sign-in
with **Telegram**, SMS off (SI-1, D-101).

### Before the first run (once)

1. **The Telegram bot token**, in a root-only file. On the server:

   ```bash
   sudo install -d -m 700 /etc/markx /etc/markx/secrets
   ```

   ```bash
   sudo bash -c 'umask 077; read -rsp "Telegram bot token: " t; printf "%s\n" "$t" > /etc/markx/secrets/telegram-bot-token; echo'
   ```

   then paste the token (it is not shown) and press Enter. Never in chat, a
   command line or Git.
2. **A bucket for pictures.** MarkX keeps public product pictures apart from
   private documents (blueprint F.6; the settings refuse one bucket for
   both), so it needs a third bucket, public, beside the two that exist.
   **It does not exist yet** (the founder's decision and a small storage
   cost; the name below follows the other two). On the server:

   ```bash
   gcloud storage buckets create gs://markx-pictures-284929371615 --location=europe-west3 --uniform-bucket-level-access
   ```

   ```bash
   gcloud storage buckets add-iam-policy-binding gs://markx-pictures-284929371615 --member="serviceAccount:$(curl -s -H 'Metadata-Flavor: Google' http://169.254.169.254/computeMetadata/v1/instance/service-accounts/default/email)" --role=roles/storage.objectAdmin
   ```

   ```bash
   gcloud storage buckets add-iam-policy-binding gs://markx-pictures-284929371615 --member=allUsers --role=roles/storage.legacyObjectReader
   ```

   The last command gives everybody the role **Storage Legacy Object Reader**: they may
   open a picture whose exact address they have, and may not list the pictures. Only
   MarkX's own account, which has the role of the second command, lists them (D-145;
   [Google: making data public](https://cloud.google.com/storage/docs/access-control/making-data-public)).
   What everybody may do can be read at any time, and changes nothing:

   ```bash
   gcloud storage buckets get-iam-policy gs://markx-pictures-284929371615 --flatten="bindings[].members" --filter="bindings.members=allUsers" --format="value(bindings.role)"
   ```

   It answers one line, `roles/storage.legacyObjectReader`.

   (These need an account allowed to create buckets, for example the
   architect's own after `gcloud auth login`; the server's own account may
   not be. If the project forbids public buckets, the last command fails:
   UNKNOWN until tried; then pictures need another way, F-15.)
3. **Writing to storage.** The launch stops, saying so, if the server's
   access scopes allow only reading Cloud Storage (Google's default for a
   new machine): then stop the machine, set "Allow full access to all Cloud
   APIs" (or Storage: Read Write), and start it again.

### The command

On markx-server, as the ubuntu user:

```bash
sudo bash -c 'test -d /opt/markx/.git || git clone --quiet --branch main https://github.com/shumetmamo21-cyber/markx-marketplace.git /opt/markx; /opt/markx/infra/production/launch.sh'
```

`infra/production/launch.sh` then, in about 15 to 30 minutes on the first
run when the images are built on the e2-small, and much sooner when they come ready-made from GitHub
(D-194; about an hour after a change came to `main`):

1. takes the code from `main` into `/opt/markx`, and runs that copy of itself;
2. checks the server: root, Docker and Compose, the tools, the token file
   (owner root, mode 600, folder 700, a token's shape), the address (from
   Google's metadata server: 35.234.81.91 becomes `35-234-81-91.sslip.io`,
   which must resolve to it), that the machine may write to Cloud Storage,
   and that all three buckets answer its account;
3. makes MarkX's own secrets **once** (four database passwords, the session
   and encryption keys, the Telegram webhook secret, the backup keys) and
   every settings file in `/etc/markx`, never overwriting a value that is
   there; only the bot token follows its file;
4. takes the three images ready-made from GitHub when it is proved that they were built from this
   commit on `main`, or builds them here, and says which (`deploy.sh images`, D-194); installs
   certbot from Ubuntu when missing, starts with a temporary
   certificate, deploys (`deploy.sh deploy`: check, a verified
   backup, migrate, start), then gets the real certificate from Let's
   Encrypt (`deploy.sh certificate issue`, without an email address,
   `MARKX_ACME_EMAIL=none`) and installs the renewal and watch timers;
5. asks Telegram for the bot's username before the start and registers its
   webhook after it (`python -m markx.ops.telegram_setup`, inside the API's
   container, so the token stays there);
6. runs the checks (`deploy.sh check`, readiness over HTTPS, a verified
   backup set, the secrets copy) and prints a short summary in English and
   Amharic. The whole log is in `/var/log/markx/launch-<time>.log` (root
   only).

**Safe to run again**, for example after a change on `main`: nothing made
once is made again, nothing set is overwritten, a certificate that is not
due is never ordered again (`--keep-until-expiring`), and a deployment of
the same release changes nothing. **It never prints a secret**: the summary
and the log name settings and files, never their values.

What it writes (all on the server, none in Git): `/etc/markx/compose.env`
(not secret; the address, `MARKX_BOT_CHECK_PROVIDER=off`, the memory limits
for an e2-small: PostgreSQL 512 MB, API 512 MB, worker 352 MB, web 288 MB,
proxy 64 MB, backup 256 MB, migration 384 MB, PROVISIONAL P-111-4),
`api.env`, `migrate.env`, `postgres.env`, `web.env`, `backup.env` (secret,
root, 600), the backup keys' public and signing halves, and the **recovery
key** in `/root/markx-recovery/` (below).

### After the launch

- **The backup recovery key** is in `/root/markx-recovery/recovery-<time>.key`.
  Without it no backup can ever be opened; while it is on the server, whoever
  takes the server can open them. The founder takes it away in one visit to
  Google Cloud, step 3 (`docs/runbooks/one-visit-to-google-cloud.md`, D-152):
  into Secret Manager, onto paper, and only then off the server. Every summary
  reminds you while it is there.
- **The rest that needs the founder's own Google account** is in the same
  visit: the pictures store, a monitor, a test restore, new secrets.
- **The first staff account** is made by hand, once: there is no command for
  it on a real server yet. **First sign in with Telegram on the website**
  ("Continue with Telegram", type the code the bot shows (D-130), then "Create
  a new account"), with the Telegram
  account of the founder's own phone number: a phone number never connects
  Telegram to an existing account (F-36, D-121), so the staff role must go
  to the account the founder already signed in to. Then run the Python
  snippet in `docs/SETUP.md` ("Become a seller by hand") inside the API's
  container (`docker compose ... run --rm -T api python -`), with that same
  phone number and a long password; it adds the staff role to that account
  and prints the authenticator secret once. Then open `/en/admin/sign-in`,
  continue with Telegram, and enter the password and the authenticator
  code.
  **If the staff account was made before the founder ever signed in with
  Telegram** (what this document said until D-121), the number alone no
  longer reaches it. Make its invitation link by hand, once, with the second
  snippet in the same section of `docs/SETUP.md`, open it in Telegram and
  share the number with the bot's button; then sign in as above.
- **Everyone else joins by an invitation link** (F-37, D-127): a super
  administrator makes one on the Staff accounts page and confirms whoever
  accepted it; a shop's owner or manager does the same on the Team page. No
  account is made from a typed phone number any more.
- **Accounts made by number before that, without a Telegram account** (D-121).
  Since D-121 each is reached only by its owner signing in with its email
  address and password, or by the older invitation link (Team page for a
  shop's member, Staff accounts page for staff). To see how many there are, on
  the server:

  ```bash
  docker compose ... exec -T postgres psql -U postgres -d markx -c "
    select count(*) filter (where s.user_id is not null) as staff_accounts,
           count(*) filter (where s.user_id is null and m.user_id is not null) as shop_team_members,
           count(*) filter (where s.user_id is null and m.user_id is null) as other_accounts,
           count(*) filter (where u.email is not null) as with_an_email_address,
           count(*) filter (where u.last_seen_at is null) as never_signed_in_to
    from users u
    left join staff_members s on s.user_id = u.id
    left join (select distinct user_id from seller_members where is_active) m on m.user_id = u.id
    where u.phone is not null and u.telegram_id is null and u.bound_telegram_id is null;"
  ```

  It prints counts only, no names or numbers. `never_signed_in_to` accounts
  of staff and team members get an invitation link; an account with an
  email address signs in with it and connects Telegram on its account page;
  any other account has no way in while SMS is off, and needs the founder's
  decision (F-24). How the number of an unused account can be freed:
  `docs/DECISIONS.md`, D-127, section 6.
- **Alerts** stand on the staff area's Operations page, but until the staff
  Telegram group exists they reach nobody's phone, only the log: set
  `MARKX_ALERT_TELEGRAM_CHAT_ID` in `/etc/markx/api.env`, run the launch
  again, then `deploy.sh alert-test`. The launch also puts what was written by hand into
  the encrypted copy of the settings, so that it comes back after a loss (D-201). The closing words of the launch say whether
  they are on (D-150).
- **Email** stays off until the architect writes its four secret settings
  into `/etc/markx/api.env`: "Email, before the domain exists" below says
  which, and how to see that a test email arrives.
- **Turnstile** stays off until the founder switches it on:
  `MARKX_BOT_CHECK_PROVIDER=turnstile` in `compose.env`, the widget's keys in
  `api.env` and `web.env`, then run the launch again.
- Day to day, `deploy.sh status` (it repeats that the check is off),
  `deploy.sh check`, `deploy.sh backup`; with
  `MARKX_COMPOSE_ENV=/etc/markx/compose.env` and the script at
  `/opt/markx/infra/production/deploy.sh`.

### Email, before the domain exists (D-122)

MarkX emails two things, in English and Amharic: a link that confirms an
email address, and a link that chooses a new password ("Forgot password?").
Until MarkX has a domain it sends them from the founder's own mailbox at an
ordinary mail provider (a Gmail account), signed in to with an **app
password**. Later the domain's own mail takes over: only the four settings
change, never the code, as long as its mail server is signed in to with the
mailbox's own address (a sending service with a user name of its own would
need one setting more).

**Off until it is set up.** While one of the four settings is missing,
nothing is sent, no page offers a link by email, and everything works as
before; `docker compose ... logs api` names what is missing when some are set
and others not. The four values stand **only** in `/etc/markx/api.env` on the
server (root, mode 600): never in this repository, in chat, in a screenshot
or on a command line. The founder gives them to the architect.

**On a server that runs an earlier release,** first run the launch once (the
one-line command above) with the release that has this section: only then does
the server know the commands below. Email stays off all the while.

**1. Make the app password** (the founder, once, signed in to that mailbox).
Google asks for 2-Step Verification to be on for the account, and then makes
app passwords at <https://myaccount.google.com/apppasswords>: 16 letters,
shown once. It is made for MarkX alone, so it can be taken back without
changing anything else; Google ends every app password when the account's own
password is changed (Google's page:
<https://support.google.com/accounts/answer/185833>).

**2. Write the four settings** (the architect). On the server, this one
command asks for each of them by name and writes the four lines into
`/etc/markx/api.env`, in place of older ones. The password is not shown while
it is typed or pasted:

```bash
sudo bash -c 'f=/etc/markx/api.env; q=$(printf "\047"); umask 077; new=(); for n in MARKX_EMAIL_ADDRESS MARKX_EMAIL_SMTP_SERVER MARKX_EMAIL_SMTP_PORT MARKX_EMAIL_SMTP_PASSWORD; do s=; [ "$n" != MARKX_EMAIL_SMTP_PASSWORD ] || s=-s; until read -r $s -p "$n: " v || exit 1; [[ "$v" != *[\\$q]* ]]; do printf "\nIt cannot hold %s or \\\\ here. Once more.\n" "$q"; done; new+=("$n=$q$v$q"); done; [ -z "$(tail -c1 "$f")" ] || echo >> "$f"; for l in "${new[@]}"; do sed -i "/^${l%%=*}=/d" "$f"; printf "%s\n" "$l" >> "$f"; done; echo; echo "The four settings are in $f"'
```

| It asks for | What to answer |
| --- | --- |
| `MARKX_EMAIL_ADDRESS` | the mailbox MarkX sends from: the whole address, nothing around it. People see it as the sender, beside the name MarkX, and answers and bounces arrive there |
| `MARKX_EMAIL_SMTP_SERVER` | the provider's outgoing mail server (SMTP): its host name alone. Gmail's is on Google's page <https://developers.google.com/workspace/gmail/imap/imap-smtp>, "Outgoing Mail (SMTP) Server" |
| `MARKX_EMAIL_SMTP_PORT` | `587` (STARTTLS) or `465` (TLS from the start), as the same page says; a real server refuses to start with any other. Google Cloud lets both out, and blocks port 25 |
| `MARKX_EMAIL_SMTP_PASSWORD` | the app password from step 1, never the mailbox's own password. The spaces Google shows it with may stay or go |

Type each value as it is, without quotes. The command puts single quotes
around it in the file, so that Docker Compose leaves signs such as `$` and `#`
in a password alone. It asks again for a value with a single quote or a
backslash in it (no app password has one). It writes only after the last
answer: stopped before that (Ctrl+C, a lost connection), it has changed
nothing. The launch never writes, changes or removes these four lines.

**3. Send a test email** to an address whose inbox you can open, before
anyone can use it:

```bash
sudo MARKX_COMPOSE_ENV=/etc/markx/compose.env /opt/markx/infra/production/deploy.sh email-test name@example.com
```

(with your address instead of `name@example.com`). It uses the four lines as
they stand in the file now. What it prints:

| It says | It means |
| --- | --- |
| `SENT: the mail server took the test email` and `email-test: PASSED` | now **open that inbox**, and its spam folder: "MarkX: Test email / የሙከራ ኢሜይል" must be there, in both languages. Only that is the proof. Not there? Look again after a few minutes. In the spam folder? Mark it as "not spam", and tell the founder |
| `NOT SENT: email is OFF on this server. Not set: ...` | the named lines are missing or empty |
| `NOT SENT: the mail server does not accept the mailbox and its app password` | make a new app password (step 1); check the address |
| `NOT SENT: ...` with "could not be reached", "did not answer in time", "could not be encrypted" or "offers no signing in" | check the server's name and the port |
| `NOT CERTAIN: ...` | the connection broke after the email was handed over: look in the inbox and the spam folder first, and try again only if nothing is there |
| `NOT SENT: a setting of this server is not right: ...` | which one, and what it must look like, is in the same line: step 2 again |
| any other `NOT SENT: ...` | what to do is in the same line |

Lines that begin with `{` are MarkX's own log. Nothing it prints holds the
password, the mailbox or your address, and it ends with `email-test: PASSED`
only when the mail server took the email. Each test counts as one of the day's
emails.

**4. Switch it on:** run the launch once more (the one-line command above).
It keeps the four lines and starts MarkX with them. Then, on the website,
"Forgot password?" shows "1. By email", and a new account gets its link. To
try "Forgot password?" itself, use an ordinary account whose address is
confirmed: a staff account, the founder's own too, never gets such a link
(P-119-10), and the page does not say so. Then make a new secrets copy, which
the launch does by itself only when it has made a secret of its own:

```bash
sudo MARKX_COMPOSE_ENV=/etc/markx/compose.env /opt/markx/infra/production/deploy.sh escrow-secrets
```

**To switch it off again**, run the command of step 2, answer the last
question with the Enter key alone, and run the launch again. Links that went
out keep working until they expire.

**What to know while it runs:**

- **Keep the mailbox as safe as a staff account.** Google's help says that
  what a mail program sends through Gmail's SMTP server is copied into the
  mailbox's own "Sent" folder
  (<https://support.google.com/mail/answer/78892>), so expect a copy of every
  email there, with the person's address and their link. Whoever can open the
  mailbox could ask for a link for any customer whose address is confirmed,
  read it there, and choose a new password for that account. So nobody but
  the founder opens it, 2-Step Verification stays on, it is on no shared
  phone or computer, it forwards to nobody, and it is used for nothing else.
  Empty "Sent" from time to time: customers' addresses would stay there.
- **Under 400 emails in any 24 hours, all together** (`email.daily_total`,
  399, PROVISIONAL P-122-1; tests and both kinds of link), of which at most
  300 confirm an address (`email.daily_confirmations`, P-122-2), and at most 50
  tell people that something changed on their account (`email.daily_notices`,
  P-130-4: a new password, Telegram connected, a corrected address). Google allows
  a personal mailbox 500 and stops it for up to a day beyond that. An alert
  says when most are used, and when they are used up (`email.budget` for all
  of them, `email.confirmations` for those 300, `email.notices` for those 50). These alerts and the next one
  go where every alert goes: they always stand on the staff area's Operations
  page, and are also sent to the staff's Telegram group, until that exists only
  to the log.
- **When the mail server takes nothing from MarkX** (a wrong or ended app
  password, no answer, the mailbox's own limit), MarkX waits before it tries
  again, and an alert is raised (`email.failures`: at once for the password,
  for a server that offers no signing in, and for the mailbox's limit; after
  three failures otherwise). The alert ends with the next email that goes out,
  a test email too, or when email is switched off, and never by itself.
- **A mail server that lets MarkX in and then takes no email** starts no such
  wait, because each time the trouble may be one address's own: people are
  still promised a link, and the alert comes after three failures.
- **What people are told then:** when the total is used up, and all through a
  wait of more than 5 minutes, whoever asks for a link reads that MarkX cannot
  send email now. In a shorter wait the link is promised, because MarkX soon
  tries again; and whoever asks first after a longer wait is the next try, and
  gets no link if the trouble goes on. Making an account or adding an address
  goes on; that email goes out by itself if there is room again within 6
  hours, and otherwise the account page offers the link again. The other ways
  back into an account keep working. Only `email.daily_total` set to 0 takes
  the offers off the pages.
- **When the mail server does not take one person's email** (their address, or
  no answer to it), nobody else's waits. A confirmation is tried again after 5,
  15, 45 and 120 minutes, a reset link once more after 5, and then given up.
  An address the server refuses for good is not tried again.
- **The links open the site's address of the day** (`MARKX_PUBLIC_ORIGIN`):
  links sent before the address changes to the real domain lead to the old
  one, and must be asked for again.
- **Spam.** The mailbox is a personal one and the links lead to an
  sslip.io address: some providers may put the emails in the spam folder.
  How many do is UNKNOWN until it is tried with real addresses; the pages
  tell people to look there. The domain's own mail (with SPF, DKIM and
  DMARC records) is the lasting answer.
- **The app password** is changed as `docs/runbooks/secret-rotation.md` says.
  Whether Google asks the founder to confirm the first sign-in from the
  server is UNKNOWN: if the test email is refused though the values are
  right, sign in to the mailbox in a browser and look for a message there.

### Risks of this launch, said plainly

- **sslip.io is shared.** Let's Encrypt counts every sslip.io name against
  one weekly limit (sslip.io is not on the Public Suffix List; sslip.io says
  Let's Encrypt raised its limit). If the limit is reached the launch keeps
  the temporary certificate, says so, and a later run tries again. For the
  same reason another sslip.io site could set cookies that browsers send to
  MarkX's address: MarkX's cookies do not use the `__Host-` prefix that would
  refuse them (recorded in D-111; a real domain ends both).
- **No "are you a person" check**: only the rate limits stop a robot
  (P-111-1).
- **One account for everything on Google**: the API, the worker and the
  backup share the server's service account. The backup bucket's retention
  (44 days) and the account's rights (add and read only, checked by Google
  before every backup) keep the backups safe from the server; the separate
  read-only and no-delete keys of the S3 design do not exist on Google.
- Untried on the real server: everything above. The facts above are the
  founder's; whatever the launch's summary says is the truth on the day.
- **The first launch, 2 December 2026 (D-112).** Three workarounds were
  needed on markx-server and are fixed in the code: certbot refused the
  deploy hook (it now starts with `env`); two API processes were killed
  while starting (one process below 4 GB of memory, and 60 seconds for
  uvicorn's health check); the code, cloned with a strict umask, was
  unreadable to the containers (the images and the launch now make it
  readable). After the fix is on `main`, remove the temporary certbot
  wrapper and `MARKX_CERTBOT_COMMAND` from the server before running the
  launch again: the launch refuses that setting.

## The four kinds of status used here

| Mark | Meaning |
| --- | --- |
| **Tested** | Implemented and exercised by an automated test or the local rehearsal, with the result recorded in `docs/DEVELOPMENT_STATUS.md` |
| **Prepared** | Implemented, but never connected to the real service it is for (it cannot be: the account does not exist) |
| **Founder** | Waits for a decision or an account only the founder can make |
| **Real world** | Can only be proven on a real server with real traffic |

## The shape

One server, Docker Compose, six long-running containers and one one-time
step (blueprint F.0, F.13):

```text
                 internet
                    |
          80, 443   v
   +---------------------------+   edge network (the only one with ports)
   | proxy  nginx, uid 101     |
   +---------------------------+
        |  /api/...    |  everything else
        v              v                     frontend network: internal, no way out
   +-----------+  +-----------+              (172.30.10.0/24; the API trusts
   | api       |<-| web       |               forwarded addresses from it only)
   | FastAPI   |  | Next.js   |
   | uid 999   |  | uid 1000  |
   +-----------+  +-----------+
        |                                    backend network: internal, no way out
        v
   +-----------+  +-----------+  +-----------+  +-----------+
   | postgres  |<-| worker    |  | backup    |  | migrate   |  (profile; one-time)
   | 17.12     |  | jobs and  |  | nightly   |  | alembic   |
   |           |  | schedules |  | set (*)   |  | upgrade   |
   +-----------+  +-----------+  +-----------+  +-----------+
   api, worker and backup are also on the egress network: Turnstile, SMS,
   S3/R2, Telegram, the backup destination
   (*) the database and every stored file, encrypted, to an off-server bucket
       (D-094); NO destination is connected yet (F-16)
```

| Service | Image | What it does | Health check | Stop grace |
| --- | --- | --- | --- | --- |
| `proxy` | `nginxinc/nginx-unprivileged:1.28.2-alpine`, by digest | TLS, HTTP to HTTPS, routing, limits, HSTS | internal `/health` on 127.0.0.1:8081 | 15 s |
| `web` | `<prefix>/web:<release>` (`apps/web/Dockerfile`) | Pages, server-side calls to the API | `GET /healthz` (liveness) | 30 s |
| `api` | `<prefix>/api:<release>` (`apps/api/Dockerfile`) | Every business rule | `GET /api/v1/healthz/ready` (readiness) | 30 s (uvicorn drains for 20 s) |
| `worker` | the API image, `python -m markx.worker` | Scheduled jobs, the outbox, pictures; also the scheduler | `--check-heartbeat` (a pass in the last 5 min; it needs nothing but Python itself, D-128) | 60 s (finishes the row in hand) |
| `postgres` | `postgres:17.12`, by digest | The database, on a named volume, data checksums on | `pg_isready` | 60 s |
| `backup` | `<prefix>/backup:<release>` (the `backup` stage of `apps/api/Dockerfile`), `python -m markx.backup serve` | A backup set (database and files) at start-up and daily: encrypted, uploaded, read back, signed; retries (D-094). It never deletes a backup and never runs retention (D-096); on staging and production it does not start without the bucket's object lock | a verified set under 26 h old, off-server on staging and production | 30 s |
| `migrate` | the API image, `alembic upgrade head` | The one-time migration step; never started by `up` | — | — |

`<prefix>` is `MARKX_IMAGE_PREFIX` (default `markx`); `deploy`, `rollback`
and the automatic return after a failed deployment all use it (D-103).

Hardening on the application containers (**Tested** by the rehearsal):
unprivileged users whose ids are set in the Dockerfiles (uid and gid 999
for the API, worker and backup images; the web image's `node` user checked
to be 1000 at build time; D-103), read-only root file systems with `tmpfs`
for `/tmp`, `no-new-privileges`, every Linux capability dropped, `init` for
signal handling, memory, **CPU and process** limits on every service
including the migration step (D-103; sized for a small server, no CPU limit
above 1.0 so a one-CPU server starts; PROVISIONAL P-103-2, each can be
changed in `compose.env`), and log rotation (5 files of 10 MB per
container). Every image pulled from outside (PostgreSQL, nginx, and the
Python, PostgreSQL and Node.js base images) is pinned to its **digest** as
well as its version, so a re-pushed tag cannot change what runs;
`infra/check-image-pins.sh`, in CI, refuses a tag alone (D-103).

### Liveness and readiness

| Endpoint | Question | Used by |
| --- | --- | --- |
| `GET /api/v1/healthz/live` | Does the API process answer? Touches nothing else | an outside monitor; never restarts on a database outage |
| `GET /api/v1/healthz/ready` | Database answers, schema is this release's, both file stores answer | the container check, the proxy's start order, `deploy.sh`, an outside monitor |
| `GET /api/v1/healthz` | API and database (D-064, unchanged) | existing monitors |
| `GET /api/v1/healthz/worker` | Has a scheduled job started in the last five minutes? (D-064) | an outside monitor |
| `GET /healthz` (web) | Does the web server answer? | the container check |

Readiness answers in fixed words only (`ready`/`not_ready`, `up`/`down`,
`current`/`behind`/`ahead`/`unknown`, `not_used`); the details (which
migration, which store, why) go to the log. The storage probe asks the
provider at most once every 15 seconds, whoever calls. **Tested.**

## Settings

Two kinds of file, both **outside the repository**, on the server only:

- `/etc/markx/compose.env`: **not secret**; what the Compose file needs.
- `/etc/markx/*.env` and `/etc/markx/backup-signing.key`: **secret**, owner
  root, mode 600 (the signing key: owner 999, mode 400).
  `/etc/markx/backup-public.key`: not secret (root, 644). `deploy.sh check`
  refuses wrong owners, wrong modes, example values, and a backup
  **recovery** key anywhere in `/etc/markx` (it never belongs on the server).

Templates with placeholders only: `infra/production/env/*.env.example`. The
API refuses to start on staging or production, naming every problem and
never a value, if a rule below is broken (**Tested**:
`tests/deployment/test_production_config.py`).

### Compose and proxy (`compose.env`)

| Setting | For | Required | Purpose |
| --- | --- | --- | --- |
| `MARKX_ENV` | all | yes | `staging` or `production`; `deploy.sh` refuses anything else |
| `MARKX_CONFIG_DIR` | all | default `/etc/markx` | where the secret files are |
| `MARKX_SITE_HOSTNAME` | proxy | yes | the one hostname the site answers on (**Founder**: no domain yet) |
| `MARKX_PUBLIC_ORIGIN` | web | yes | `https://<hostname>`; the API has the same value in `api.env` |
| `MARKX_READY_IMAGES` | `deploy.sh` | no | `off`: always build the images here (D-194) |
| `MARKX_MEDIA_ORIGIN` | web (when it starts, D-194) | yes | the picture CDN's own origin (F.6; **Founder**, F-15) |
| `MARKX_HSTS_MAX_AGE` | proxy | default 31536000 | HTTPS-only memory in browsers |
| `MARKX_TLS_DIR` | proxy, worker | default `/etc/markx/tls` | `fullchain.pem` (644), `privkey.pem` (owner 101, 400); the worker reads the certificate's expiry |
| `MARKX_ACME_DIR` | proxy | default `/var/lib/markx/acme` | certificate challenges |
| `MARKX_TLS_RENEWAL` | deploy.sh | default `none` | `none`: certificates are installed by hand (`deploy.sh certificate install`); `certbot`: Let's Encrypt, renewed by the timer (D-103). The launch at 35-234-81-91.sslip.io sets `certbot` (D-111) |
| `MARKX_ACME_EMAIL` | deploy.sh | with `certbot` | Let's Encrypt's account address, or `none` to register without one (D-111; an empty or example value is refused). `certificate issue` keeps a certificate that is not yet due (`--keep-until-expiring`) |
| `MARKX_BOT_CHECK_PROVIDER` | api, worker, migrate, web | yes | D-111: the one setting for the "are you a person" check, given to every service that reads it. `turnstile`, or `off` (the founder's launch decision, PROVISIONAL P-111-1: no check; said at every start, by `deploy.sh status` and on the staff Operations page). Left out, the API refuses to start (it would be the fake). A value in `api.env` is not used |
| `MARKX_TLS_WARN_DAYS` | worker, deploy.sh | default 21 (8 to 90) | days before expiry the watch alerts and `certificate check` fails (PROVISIONAL, P-103-1) |
| `MARKX_IMAGE_PREFIX` | all, deploy.sh | default `markx` | the images' name prefix (D-103) |
| `MARKX_BACKUP_HOST_DIR` | backup | default `/var/backups/markx` | where dumps are written (owner 999) |
| `MARKX_FRONTEND_SUBNET` | api, networks | default `172.30.10.0/24` | the proxy network; becomes `MARKX_TRUSTED_PROXIES` |
| `MARKX_API_WORKERS`, `MARKX_WEB_PROCESSES` | api, web | 1 | how many processes share the work (D-112, D-199). Each launch writes as many as the machine carries (`infra/production/sizes.sh`) |
| `MARKX_API_WORKER_HEALTHCHECK_SECONDS` | api | default 60 | with more than one process, how long each has to answer uvicorn's health check before it is killed and replaced (D-112, PROVISIONAL P-112-1; uvicorn's own default, 5, killed every process on markx-server while the app was still loading) |
| `MARKX_PUBLIC_BIND`, `MARKX_HTTP_PORT`, `MARKX_HTTPS_PORT` | proxy | defaults `0.0.0.0`, 80, 443 | where the proxy listens |
| `MARKX_*_MEMORY`, `MARKX_*_CPUS`, `MARKX_*_PIDS`, `MARKX_DB_*` | each service, the database | defaults in the file | each part's share of the machine (D-103, D-199): each launch writes it anew from what the machine has; a value chosen by hand stays (`docs/runbooks/a-bigger-machine.md`). A CPU limit above the machine's processors stops a container from starting; the launch says so |
| `MARKX_RELEASE` | all | set by `deploy.sh` | the image tag (the Git commit) |

### API, worker and migration step (`api.env`, `migrate.env`)

`MARKX_ENV` and `MARKX_TRUSTED_PROXIES` are set by the Compose file itself.

| Setting | Secret | Rule on staging and production |
| --- | --- | --- |
| `MARKX_DATABASE_URL` | yes | the `markx_app` role; no `dev-only` password |
| `MARKX_MIGRATION_DATABASE_URL` | yes, in `migrate.env` only | the `markx_migrator` role; `api.env` holds it **without** a password, so the API and worker cannot change the schema |
| `MARKX_SECRET_KEY` | yes | at least 32 characters, not the development key |
| `MARKX_ENCRYPTION_KEY` | yes | a real Fernet key, not the development key (new in D-091); keep a copy off the server |
| `MARKX_PUBLIC_ORIGIN` | no | `https://` and a bare origin, no path (new) |
| `MARKX_COOKIE_SECURE` | no | `true` |
| `MARKX_TRUSTED_PROXIES` | no | must be set explicitly (new); `*` and `0.0.0.0/0` are always refused |
| `MARKX_LOG_LEVEL` | no | a real level everywhere (new); not `DEBUG` on a real server (new) |
| `MARKX_TURNSTILE_SECRET_KEY`, `MARKX_TURNSTILE_SITE_KEY`, `MARKX_TURNSTILE_ALLOWED_HOSTNAMES` | the secret key | with `MARKX_BOT_CHECK_PROVIDER=turnstile` (now in `compose.env`, D-111): both keys; not Cloudflare's test keys; not `localhost` (D-084, D-085); the fake is refused. With `off`: not needed. **Prepared**: no production widget |
| `MARKX_SMS_PROVIDER`, `MARKX_SMS_API_URL`, `MARKX_SMS_API_KEY`, `MARKX_SMS_SENDER_ID` | the key | `http` with all three (D-089). **Founder** (F-11): no provider, so a real server cannot start today |
| `MARKX_FILE_STORAGE_PROVIDER` and `MARKX_STORAGE_*` | the access keys | `s3` or `r2`, two different buckets, `https://` endpoint (D-090). Or `gcs` (D-111): Google Cloud Storage as the server's own service account, **no key** (a key is refused), Google's own address only, still two different buckets |
| `MARKX_GCS_METADATA_URL` | no | `gcs` only: where the machine's token comes from; must be left empty on a real server (Google's metadata server, `http://169.254.169.254`). The backup service reads the same setting |
| `MARKX_PUBLIC_MEDIA_BASE_URL` | no | `https://` on a host other than the site's (F.6). **Founder** (F-15) |
| `MARKX_EMAIL_ADDRESS`, `MARKX_EMAIL_SMTP_SERVER`, `MARKX_EMAIL_SMTP_PORT`, `MARKX_EMAIL_SMTP_PASSWORD` | **all four** | optional: email is off until all four are set, and nothing is sent (D-122; "Email, before the domain exists" above). The port is `587` or `465`, always encrypted; the server is a real host name, not this machine. **Founder**: the mailbox and its app password |
| `MARKX_EMAIL_SMTP_USER`, `MARKX_EMAIL_DKIM`, `MARKX_EMAIL_SPF_INCLUDE`, `MARKX_EMAIL_SPF_AT` | no | a mail service's own sign-in name, and how it calls its lines at the domain (D-197; `docs/runbooks/the-domain.md`) |
| `MARKX_EMAIL_TIMEOUT_SECONDS` | no | default 20 (at most 60): the longest one email may keep the worker waiting, from the first connection to the server's last answer |
| `MARKX_TELEGRAM_BOT_TOKEN`, `MARKX_ALERT_TELEGRAM_CHAT_ID` | the token | optional; without both, alerts stand on the staff area's Operations page and in the log but are sent to nobody, and the API and worker say so at start-up (new). **Founder** |
| `MARKX_TELEGRAM_PUSH_PROVIDER`, `MARKX_TELEGRAM_PUSH_TIMEOUT_SECONDS` | no (the token above is) | unset or `none` today: no bot exists, every Telegram delivery is recorded `unavailable` and a start-up warning says so; `fake` is refused; `bot_api` needs `MARKX_TELEGRAM_BOT_TOKEN` (D-092). **Founder** (N-1) |
| `MARKX_TELEGRAM_LINKING_ENABLED` | no | `false` (default): connecting Telegram is off, the webhook answers 404. `true` needs the two below or the API refuses to start (D-093). **Founder** (N-1) |
| `MARKX_TELEGRAM_BOT_USERNAME` | no | the bot's username without `@`; required when linking is on |
| `MARKX_TELEGRAM_WEBHOOK_SECRET` | **yes** | 32 to 256 of `A-Z a-z 0-9 _ -`, repeated by Telegram in `X-Telegram-Bot-Api-Secret-Token`; required when linking is on; test or development values refused (D-093) |
| `MARKX_TELEGRAM_LINK_TTL_MINUTES` | no | `10` (2 to 30): how long a connection link works |
| `MARKX_ALLOW_NEWER_SCHEMA` | no | only during an acknowledged compatible rollback, together with `deploy.sh rollback RELEASE --accept-newer-schema`; remove it before the next deploy, which refuses to start while it is on (`docs/runbooks/rollback.md`; D-103) |
| `MARKX_WORKER_HEARTBEAT_FILE` | no | set by the Compose file for the worker (new) |
| `MARKX_PASSWORD_PLACES` | no | default 1, 1 to 16: how many passwords one API process works out at the same time (D-190, PROVISIONAL P-190-2): one for each processor that `MARKX_API_CPUS` gives it. Each needs 46 MiB meanwhile, 64 for a password kept before D-190. Measure with `python -m scripts.measure_passwords` |
| `MARKX_DB_POOL_SIZE`, `MARKX_DB_MAX_OVERFLOW`, `MARKX_STORAGE_*_TIMEOUT_SECONDS`, `MARKX_STORAGE_MAX_OBJECT_BYTES`, `MARKX_STORAGE_SERVER_SIDE_ENCRYPTION`, `MARKX_SMS_TIMEOUT_SECONDS`, `MARKX_TURNSTILE_TIMEOUT_SECONDS`, `MARKX_*_SESSION_*_MINUTES`, `MARKX_TOTP_ISSUER`, `MARKX_WORKER_POLL_SECONDS` | no | defaults are the intended values |
| `MARKX_STORAGE_DIR` | no | set by the Compose file to a `tmpfs`; nothing writes there on a real server any more: the fake push sender is refused there (D-092) |

### Web (`web.env` and `compose.env`)

The web container refuses to start on staging or production without these
(`apps/web/deploy/check-env.mjs`; **Tested**):

| Setting | Where | Rule |
| --- | --- | --- |
| `MARKX_ENV` | Compose | `local`, `test`, `staging` or `production`; anything else is refused |
| `NODE_ENV` | Compose | `production` |
| `MARKX_API_ORIGIN` | Compose | `http://api:8000` (the internal address) |
| `MARKX_PUBLIC_ORIGIN` | Compose | `https://` origin |
| `MARKX_MEDIA_ORIGIN` | Compose | `https://` origin on another host |
| `MARKX_TURNSTILE_SITE_KEY` | `web.env` | set, not a Cloudflare test key; not needed while `MARKX_BOT_CHECK_PROVIDER=off` (D-111), when the pages show no widget |
| `MARKX_BOT_CHECK_PROVIDER` | Compose (from `compose.env`) | `off`: no site key needed, and the web server says at every start that the check is off |
| `MARKX_SEARCH_ENGINES` | `compose.env` | empty (as now), or `allow`: `allow` lets search engines list the site, only at its own domain; anything else asks them on every page not to. `deploy.sh search-engines open` and `closed` write it (D-141, D-197) |
| `MARKX_HSTS_MAX_AGE` | — | must NOT be set at run time; the proxy sends HSTS |

### Database (`postgres.env`)

| Setting | For | Purpose |
| --- | --- | --- |
| `POSTGRES_PASSWORD` | postgres | the superuser; used for restores and drills only |
| `MARKX_DB_MIGRATOR_PASSWORD`, `MARKX_DB_APP_PASSWORD`, `MARKX_DB_READONLY_PASSWORD` | postgres (first start only) | the three MarkX roles (blueprint F.3); must match the URLs above |

### Backups (`backup.env`, `backup-public.key`, `backup-signing.key`; D-094)

Read by the `backup` service only; the API and the worker never hold a
backup credential or key. **None of these exists for a real server yet**
(F-16, F-19, F-20). Template: `infra/production/env/backup.env.example`.
Procedures: `docs/runbooks/backup-and-restore.md`.

| Setting | Purpose |
| --- | --- |
| `PGPASSWORD` | the `markx_migrator` password (the schema owner reads every table) |
| `MARKX_BACKUP_DESTINATION` | `s3` or `r2`; staging and production refuse `local` and `minio`. Or `gcs` (D-111): Google Cloud Storage as the server's own service account, no key; Google's own address only |
| `MARKX_BACKUP_DESTINATION_ENDPOINT_URL`, `_REGION`, `_BUCKET`, `_PREFIX` | the dedicated backup bucket, never a file bucket; `https://` only |
| `MARKX_BACKUP_DESTINATION_ACCESS_KEY_ID`, `_SECRET_ACCESS_KEY` | **its own key**, scoped to that bucket; never the file stores' key, never the machine's credentials. It may add, read and list only, **never delete** (D-096; the rights are listed in the runbook, "Activating") |
| `MARKX_BACKUP_SOURCE_PROVIDER`, `_ENDPOINT_URL`, `_REGION`, `_PRIVATE_BUCKET`, `_PUBLIC_BUCKET` | the two file buckets to copy |
| `MARKX_BACKUP_SOURCE_ACCESS_KEY_ID`, `_SECRET_ACCESS_KEY` | a **read-only** key for the two file buckets |
| `MARKX_BACKUP_SITE_HOSTNAME` | set by Compose from `MARKX_SITE_HOSTNAME`: the backups never go to where the site itself answers (BK-8, D-138) |
| `MARKX_BACKUP_HOUR_UTC` | the nightly set (default 23, 02:00 in Addis Ababa) |
| `MARKX_BACKUP_COPIER_PASSWORD`, and in `postgres.env` `MARKX_DB_COPIER_PASSWORD` | the same value in both, with `MARKX_MINUTES=on` in `compose.env` (D-198): the role that takes the whole copy of the database. The launch makes them |
| `MARKX_BACKUP_RETENTION_DAYS`, `MARKX_BACKUP_RETENTION_MIN_SETS` | **required** on a real server; the founder's decision (F-20); 0 days keeps everything. The server does not apply them (D-096): retention (`prune`) runs on a separate machine with its own key, which needs them too |
| `MARKX_BACKUP_OBJECT_LOCK_MIN_DAYS` | optional, default **30** (PROVISIONAL, D-096, F-16): the backup bucket's COMPLIANCE object lock must be at least this long on staging and production, or the service does not start. **On Google (D-111)** the bucket's RETENTION POLICY stands in for the lock (the founder's decision): at least this long, or refused; and Google is asked before every set that the server's account cannot delete from the bucket nor lift an unlocked policy. A file reused by a later set goes up again once Google would keep its copy less than this long |
| `MARKX_BACKUP_REQUIRE_OBJECT_LOCK` | a laptop and the tests only (`1` asks for the same lock check); always on for staging and production |
| `MARKX_BACKUP_RETRY_ATTEMPTS`, `_RETRY_DELAY_SECONDS`, `_MAX_AGE_HOURS`, `_LOCAL_KEEP_SETS`, `_BLOB_GRACE_HOURS` | optional: 3 attempts, 600 s, 26 h, 2 local copies, 48 h |
| `/etc/markx/backup-public.key` | the recovery key's PUBLIC half: the server encrypts, never decrypts |
| `/etc/markx/backup-signing.key` | signs manifests; secret, owner 999, mode 400 |

The **recovery key** (private) and the signer public key are kept off the
server by the founder (F-19); a restore needs only them and the bucket's
read access.

Never on the server (D-096): `verify`, `restore`, `drill` and `prune` refuse
to run on staging and production. On the recovery machine a restore logs in
with `MARKX_RESTORE_OWNER_PASSWORD` (markx_migrator) and
`MARKX_RESTORE_APP_PASSWORD` (markx_app) and never resets a role's password;
it refuses `MARKX_DB_*_PASSWORD` where the roles already exist. On the server,
`python -m markx.backup record-drill --report FILE` enters an off-server
drill's result for the watch. In `api.env`, `MARKX_BACKUP_MONITORING` (`auto`: on for
staging and production), `MARKX_BACKUP_MAX_AGE_HOURS` (26) and
`MARKX_RESTORE_DRILL_MAX_AGE_DAYS` (35) set the worker's backup alerts.

## The reverse proxy

`infra/production/nginx/` (**Tested** locally with a self-signed
certificate; **Real world** with a real certificate):

- Port 80: certificate challenges from `MARKX_ACME_DIR`, everything else a
  302 to `https://MARKX_SITE_HOSTNAME`, whatever Host the visitor sent.
- Port 443: TLS 1.2 and 1.3 only, forward-secret ciphers, no session
  tickets, HTTP/2; a request for any other name gets no certificate.
- HSTS once per answer (the API's and web app's own copies are replaced);
  no version in `Server`; no `X-Powered-By`. The pages' and the API's own
  security headers (SEC-5, D-084) pass through unchanged.
- `/api/` to the API, everything else to the web app. `/api/v1/dev/`,
  `/api/v1/docs` and `/api/v1/openapi.json` answer 404.
- Bodies: 1 MB for every API call; 66 MB for a photo of a shop's paper, on a
  location of its own (D-156: as large as a phone's camera writes one, 65 MB,
  plus the form's own bytes); 21 MB for the ten other routes that take a file
  (the largest that MarkX stores, 20 MB, plus the form's own bytes).
  `tests/deployment/test_proxy_upload_routes.py` fails when an upload
  route of the API is in neither, and the rehearsal sends 5 and 25 MB to
  some of them, and also 60 and 70 MB to the papers' own.
- Edge limits per address: 40 requests a second (burst 160) everywhere (D-170), 60
  a minute (burst 30) under `/api/v1/auth/`, 192 at the same moment (D-133). Generous on
  purpose: many Ethiopian mobile users share one carrier address; the API's
  own limits are the precise ones. **Real world**: tune with measurements.
- `X-Forwarded-For` is **set** to the address the proxy saw, never appended,
  so a visitor cannot choose their address. The API believes it only from
  the frontend network; the web server passes the same single address on
  to the API for its own calls (`apps/web/src/lib/api/forwarded.ts`).
  Before D-091 every page's server-side search counted as one visitor, the
  web container, against one search limit.
- Access log: JSON, paths only (no query string, cookie, user agent or
  referrer), with the request id the API also logs.
- No WebSocket is used today; the upgrade headers are passed to the web app
  so one added later works.
- **Cloudflare in front** (blueprint F.13, M.2: Proposed; **Founder**): not
  enabled. `snippets/cloudflare-real-ip.conf.example` says exactly what to
  change, and why the server's firewall must then admit Cloudflare only.

## Deploying, and when a deployment fails (D-103)

`deploy.sh deploy RELEASE`: check the server, the images (ready-made or built, D-194), the configuration
check, a fresh verified backup, the one-time migration, the new release's
preflight, start, verify. A failure **before** the migration changes
nothing. A failure **after** it never leaves a half-working site: the last
working release is started again automatically when it accepts the
migrated database; otherwise the API, the worker and the web app are
stopped, `/etc/markx/deploy-halted` records it, and the script prints what
to do (`docs/runbooks/rollback.md`, "A deployment halted"). Both outcomes
are **Tested** by the rehearsal with a deliberately broken release.

**Only to a release that truly accepts the database** (D-103, the founder's
rule). `MARKX_ALLOW_NEWER_SCHEMA=true` lets an older release accept a newer
database; it is for one compatible rollback, vouched for by a person, and
never decides anything by itself:

- the automatic return checks the old release with the setting **forced
  off**, whatever `api.env` says, and requires the started release to
  report the schema as `current`;
- `deploy` **refuses to start while the setting is on** (and the new
  release refuses it itself, wherever it is set), saying what to do;
- `rollback` to a release older than the database needs the setting **and**
  `--accept-newer-schema` on the command line;
- in a safe stop the backup service, and `deploy.sh backup`, run as the
  release that migrated the database, never an older one.

**Tested**: `tests/deployment/test_deploy_newer_schema.py` (the real
`deploy.sh` against a stand-in for `docker`) and the rehearsal's "the
setting left on", including the reviewer's case (a database with a later
change, the setting on, a failed update: the return refuses and stops
safely). The rehearsal ends with the setting off.

## Migrations

Forward only (AGENTS.md). Run once per release by `deploy.sh`, after a fresh
backup and before the new release starts, by the `migrate` service, the
only container with the schema owner's password. `alembic upgrade` takes a
PostgreSQL advisory lock, so a second run waits and then does nothing
(**Tested**: `tests/db/test_migration_lock.py` and the rehearsal's two
simultaneous runs). The API, the web app and the worker never migrate. See
`docs/runbooks/migrations.md`.

## What is not done

**Prepared, not connected** (the account or the thing does not exist):

- **MarkX has never run on markx-server** (D-111): `launch.sh` and
  `deploy.sh` have run only in the rehearsal, with stand-ins for Google,
  Telegram and Let's Encrypt. The pictures bucket does not exist yet, and the
  recovery key has no off-server home yet (F-19).
- The site's domain and a real TLS certificate (F-17). The install step,
  automatic renewal (certbot, on a systemd timer) and the expiry alert are
  built and rehearsed (D-103); renewal stays **off**
  (`MARKX_TLS_RENEWAL=none`) until the founder has a domain and chooses
  Let's Encrypt or a Cloudflare origin certificate
  (`docs/runbooks/tls-certificates.md`).
- Turnstile's production widget (the launch runs with the check off, the
  founder's decision, PROVISIONAL P-111-1); an SMS provider (F-11; SMS is
  off, SI-1); the pictures bucket on Google (the documents and backup
  buckets exist); a CDN and a domain for pictures (F-15; at launch Google
  serves them from the bucket's own host); the Telegram alert group.
- **The backup destination (F-16), the recovery key (F-19) and the
  retention (F-20).** The backup service (D-094) is built and tested
  against MinIO; on a real server it refuses to start until they exist.
  Until then there is no off-server backup: a disk or server loss loses
  the data. Activation steps: `docs/runbooks/backup-and-restore.md`.
- The Cloudflare edge.

**Seller notifications: a launch blocker (D-092, N-1).** The notification
system is built and tested against fakes and stand-ins: in-app messages,
Telegram and SMS delivery with a record per channel, the deadline reminder
and the failure alerts. **No outside channel is connected**: no Telegram bot,
no SMS provider, and notification SMS is switched off
(`notifications.sms_enabled`). A seller today learns of a new order only by
opening the dashboard, and an order nobody sees expires in 30 business
minutes. MarkX must not launch until at least one channel is connected and a
real order alert has been received on a seller's phone. To activate:

1. The founder decides N-1 (Telegram, SMS or both) and creates the bot
   and/or chooses the SMS provider (F-11) and approves the cost.
2. Telegram: set `MARKX_TELEGRAM_BOT_TOKEN` and
   `MARKX_TELEGRAM_PUSH_PROVIDER=bot_api`. A seller must connect Telegram
   once: the one-time link, the webhook and the account page's section are
   built and OFF (D-093); switching them on and registering the webhook are
   in `docs/runbooks/telegram-linking.md`. SMS: configure the
   provider (D-089), then a super administrator turns on
   `notifications.sms_enabled` and sets `notifications.sms_daily_budget`.
3. Place a test order to a store the founder owns and confirm the alert
   arrives; check the delivery record says `accepted` and the watch shows no
   `notifications.*` alert.

**Not built:**

- The blueprint's weekly copy to an encrypted drive the founder holds: not
  automated (a second destination, F-16).
- Versioning of the live file buckets between two nightly sets (F-14).
- An outside uptime monitor and error tracking (F-18; both need an account).
  Backup alerts are generated by the worker's watch but reach a person only
  once the Telegram alert group exists; until then, the log.
- Zero-downtime deploys: one copy of each service, so a restart drops
  requests for a few seconds. The web server stops at once on SIGTERM (Next.js
  does not drain), so pages being rendered at that moment fail.
- A firewall configuration for the server, automatic security updates of
  the host, and the spending alarm (blueprint M.3, M.12): host setup, at
  server creation.

**Real world only:** real TLS from outside, real latency from Ethiopia,
memory limits under real load, edge rate limits against real carrier
addresses, a backup to and a restore from a real off-server destination
within the four-hour target (blueprint H.2), the security review before
launch (blueprint H.7).
