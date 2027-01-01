# Runbooks

Procedures for running MarkX on a server (blueprint F.16, D-091). **No
server exists yet: none of these has been carried out on a real one.** Each
was rehearsed locally (`infra/production/rehearsal/rehearse.sh`) where a
rehearsal is possible, and says so.

| Runbook | When |
| --- | --- |
| [checklists.md](checklists.md) | Before and after every deployment |
| [deploy.md](deploy.md) | The first server, and every release after it |
| [migrations.md](migrations.md) | Every release that adds a migration |
| [rollback.md](rollback.md) | A release misbehaves |
| [backup-and-restore.md](backup-and-restore.md) | Backup sets of the database and files, alerts, the recovery machine, the monthly drill, restoring, retention away from the server, and activating off-server backups (D-094, D-096) |
| [tls-certificates.md](tls-certificates.md) | Getting and renewing the site's certificate |
| [secret-rotation.md](secret-rotation.md) | Changing a password or key |
| [one-visit-to-google-cloud.md](one-visit-to-google-cloud.md) | For the founder, on a phone: the pictures store, a monitor, the backup key, a test restore and new secrets, in one visit (D-152) |
| [staff-authenticator.md](staff-authenticator.md) | Somebody of the staff forgot the password or lost the authenticator, or one of them is to be changed (D-151, D-158) |
| [google-play.md](google-play.md) | The app for Android: a trial on the founder's phone, and the way into Google Play up to the first twelve testers, on a phone (D-204) |
| [the-new-name.md](the-new-name.md) | The marketplace gets another name: what the founder gives, what a session changes, what the founder does on the phone (D-196) |
| [the-domain.md](the-domain.md) | The site gets a name of its own, and sends its email from there: from buying the name to the first email, on a phone (D-197) |
| [the-machine-is-gone.md](the-machine-is-gone.md) | The server is broken, deleted or does not start: the founder brings everything back from a phone (D-198) |
| [a-bigger-machine.md](a-bigger-machine.md) | The site gets a bigger machine, or a smaller one again: the founder, on a phone (D-199) |
| [amharic-corrections.md](amharic-corrections.md) | The founder took corrections of the Amharic, and they are to come into the next version (D-157) |
| [inside-telegram.md](inside-telegram.md) | MarkX opens inside Telegram: the founder's taps at @BotFather, and how to see that it works (D-202) |
| [signing-in-with-google.md](signing-in-with-google.md) | People sign in with Google: the taps at Google, and how the two words get onto the server (D-205) |
| [telegram-linking.md](telegram-linking.md) | Connecting people's Telegram accounts: the protocol, and switching it on once the founder authorises the bot (D-093) |

Rules that hold in every runbook (AGENTS.md):

- Nothing is created, bought or deployed without the founder's written
  approval. The founder's existing AWS servers and payment bot are never
  touched.
- No secret is pasted into chat, a ticket, a commit or a screenshot.
- Never `docker compose down -v` on a server: it deletes the database.
- Migrations only go forward. A database is never "migrated down".
