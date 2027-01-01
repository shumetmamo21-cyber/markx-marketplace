# Changing a secret

Every secret lives in `/etc/markx` on the server (and, for recovery, where
the founder keeps it), never in Git, chat or a screenshot. The founder may
rotate any secret at any time; the Turnstile steps are in `docs/SETUP.md`.
Rotate everything after anyone with access leaves, and at the security
review of the 100th transaction (`docs/DEVELOPMENT_STATUS.md`, "Founder
reminders").

After changing a file: `docker compose ... up -d --wait <services>` (an
environment change recreates the container). `deploy.sh check` before.

**Then always make a new secrets copy (D-105, BK-5):**
`infra/production/deploy.sh escrow-secrets`, and give the founder the new
file to keep with the recovery key (`backup-and-restore.md`, "The secrets
copy"). Keep the older copies as long as any backup made while they were
current is kept: restoring an older backup needs the secrets of its time
(the `MARKX_ENCRYPTION_KEY` above all).

| Secret | Where | Steps | Who restarts |
| --- | --- | --- | --- |
| A database role's password | `postgres.env` and the URL in `api.env`, `migrate.env` or `backup.env` | 1. `alter role markx_app password '<new>'` as the superuser inside the postgres container. 2. Change the files. 3. Restart. The variable in `postgres.env` only matters for a new volume, a restore or a drill | api, worker (app role); backup (migrator) |
| `POSTGRES_PASSWORD` | `postgres.env` | `alter role postgres password '<new>'`, then the file | nothing running |
| `MARKX_PUSH_KEY` | `push.env` | The key for news on phones (D-203). The launch makes it, and no copy of the secrets takes it along. Delete the line and start the launch: it makes another one, and every phone has to say yes once more | api, worker |
| `MARKX_SECRET_KEY` | `api.env` | Change it and restart. Links already sent (tracking links, document links, links by email) stop working; sessions and anti-forgery tokens are reissued at the next sign-in | api, worker |
| `MARKX_ENCRYPTION_KEY` | `api.env` | **Not by replacing it**: staff authenticator secrets and payout account numbers encrypted with it become unreadable. Re-encryption needs a small tool that does not exist yet; build it before the first rotation | — |
| A staff member's password or authenticator (D-151, D-158) | the database | The person changes both on "My sign-in" in the staff area. Who forgot the password or lost the authenticator: [staff-authenticator.md](staff-authenticator.md) | nobody |
| Turnstile secret | `api.env` | Rotate in Cloudflare's dashboard, then the file (`docs/SETUP.md`) | api |
| Email app password (D-122) | `api.env` (`MARKX_EMAIL_SMTP_PASSWORD`) | Make a new app password for the mailbox, change the line (the value stays in single quotes), `deploy.sh email-test ADDRESS`, restart, see that the test email arrived, then take the old app password back at the provider. Changing the mailbox's own password ends every app password: then this is due at once (`docs/DEPLOYMENT.md`, "Email, before the domain exists") | api, worker |
| Google's client secret (D-205) | `api.env` (`MARKX_GOOGLE_CLIENT_SECRET`) | At Google, on the page of the client: "Add secret". Then step 8 of [one-visit-to-google-cloud.md](one-visit-to-google-cloud.md) with the same client ID and the new secret; when it works, take the old one away at Google | the visit does it |
| SMS API key | `api.env` | The provider's dashboard, then the file | api, worker |
| Storage access key | `api.env` | Create the new key at the provider scoped to the two buckets, change the file, restart, then delete the old key | api, worker |
| Telegram bot token | `api.env` | BotFather's `/revoke`, then the file. The founder does it from the phone, with the email app password: step 5 of [one-visit-to-google-cloud.md](one-visit-to-google-cloud.md) (D-152) | api, worker |
| Backup keys (D-094) | `/etc/markx/backup-public.key`, `/etc/markx/backup-signing.key`; the recovery key off the server | `python -m markx.backup keygen` on a trusted machine; install the new public and signing keys; take a set; drill with the NEW recovery key. **Keep the old recovery key and signer public key** as long as any set made with them is kept (`backup-and-restore.md`, "Rotating keys") | backup |
| Backup destination key | `backup.env` | Create the new key at the provider scoped to the backup bucket only, change the file, restart, take a set, then delete the old key | backup |
| TLS private key | `/etc/markx/tls` | `tls-certificates.md` | proxy (reload) |
