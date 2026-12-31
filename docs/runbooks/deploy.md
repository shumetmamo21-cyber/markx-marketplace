# Deploying

**Never carried out on a real server** (none exists). Rehearsed locally,
end to end, by `infra/production/rehearsal/rehearse.sh`.

## Once: preparing a new server

Only after the founder has approved the server, its monthly cost and where
it lives (blueprint M.3, O.1). These steps are the founder's or done with
the founder.

1. A long-term-support Ubuntu server, at least 2 GB of memory, an encrypted
   disk, automatic security updates, a firewall admitting 80 and 443 only
   (Cloudflare's ranges only, if Cloudflare is in front), no SSH port open
   to the world (blueprint M.3). Docker Engine and the Compose plugin from
   Docker's own repository.
2. The code: `git clone` the repository to `/opt/markx` and check out the
   commit to deploy. The server needs read access to the repository only.
3. The settings, as root:

   ```bash
   install -d -m 700 /etc/markx /etc/markx/tls
   cd /opt/markx/infra/production/env
   for f in *.env.example; do install -m 600 "$f" "/etc/markx/${f%.example}"; done
   ```

   Then edit each file and replace every `REPLACE_WITH_…` and every
   `example.invalid`. Generate each secret on the server (the commands are
   in the files); never reuse one and never send one over chat. Keep
   `MARKX_ENCRYPTION_KEY` also where the founder keeps recovery material:
   without it the encrypted columns cannot be read.
4. The backup keys and folder (D-094; `backup-and-restore.md`, "Activating
   off-server backups": the destination, the recovery key's keeper and the
   retention are the founder's decisions F-16, F-19, F-20). The keys are
   made on a trusted machine, never on the server; only the PUBLIC key and
   the signing key come here, the recovery key never does. Of the backup
   bucket's three keys only the server's (no delete) goes into `backup.env`;
   the read-only and the retention keys never come here (D-096):

   ```bash
   install -o 0 -g 0 -m 644 backup-public.key /etc/markx/backup-public.key
   install -o 999 -g 999 -m 400 signing.key /etc/markx/backup-signing.key
   install -d -o 999 -g 999 -m 700 /var/backups/markx
   install -d -m 755 /var/lib/markx/acme
   ```
5. The certificate: `tls-certificates.md` (the first start uses
   `deploy.sh certificate temporary`), then
   `infra/production/deploy.sh certificate install-timer` (D-103: renewal
   twice a day once the founder turns it on; the check every day already).
6. `infra/production/deploy.sh check` until it says `check: PASSED`.

## The Google Cloud server: one command (D-111)

On markx-server everything in "Once: preparing a new server" and "The first
deploy" is done by `infra/production/launch.sh`, run with the one command in
`docs/DEPLOYMENT.md`, "Launching on the Google Cloud server". It is safe to
run again after every change on `main`: it deploys the new release with
`deploy.sh deploy` and changes no setting or secret.

## Every release

As root on the server, after the pre-deployment checklist:

```bash
cd /opt/markx
git fetch origin && git checkout --detach <commit>
infra/production/deploy.sh deploy "$(git rev-parse --short HEAD)"
```

What it does, and stops at the first failure:

0. **Refuses to start while `MARKX_ALLOW_NEWER_SCHEMA` is on** in
   `/etc/markx/api.env` (left from a compatible rollback, `rollback.md`):
   remove the line and run it again. Nothing is changed (D-103).
1. `check` (as above). Then nginx tries the front door's settings of this commit
   (`infra/production/nginx`), in a container of its own. When it refuses them the
   script stops here: nothing was built, saved, migrated or started (D-145).
2. **The three images** (`<prefix>/api`, `<prefix>/web`, `<prefix>/backup:<release>`;
   `MARKX_IMAGE_PREFIX`, default `markx`): ready-made by GitHub when it is proved that GitHub
   built them from exactly this commit on `main`, otherwise built here, as before (D-194). One
   line says which, and why: `images: READY-MADE: …` or `images: BUILT HERE: …`. See "Ready-made
   images" below.
3. Runs the new image's configuration check (`python -m markx.ops.preflight
   --config-only --deploying`): every refused setting is named, never its
   value; `--deploying` also refuses `MARKX_ALLOW_NEWER_SCHEMA`, wherever
   it is set.
4. Starts PostgreSQL if needed; checks the database and the file stores,
   accepting pending migrations.
5. **Takes an encrypted backup** into `/var/backups/markx`.
6. **Runs the one-time migration step** (`migrate` service). A second run
   started by mistake waits for the first and does nothing.
7. Checks again: the schema must now be exactly this release's.
8. Starts or replaces every service and waits until each is healthy (the
   API means ready). The front door comes last: with other settings than it runs with
   it is started again, with the same ones it is left alone (D-145).
9. Verifies readiness, the web server and the proxy from inside, and
   appends the release to `/etc/markx/releases.log`.
10. Removes the program files (the three images) of all but the last three
    releases that ran here (D-137). Nothing else: no volume, backup, setting or
    code. Those three can be gone back to at once; an older one is built again
    from its commit with `deploy`.
11. Cuts what the image builder remembers to about 3 GB; the newest part stays, so the
    next build is not slow (D-145). Nothing else is ever pruned. (With ready-made images there is
    nothing to cut.)

Then the post-deployment verification in `checklists.md`, from outside.

**Ready-made images (D-194).** When every check of a commit on `main` has passed, the workflow "Images"
builds the three images and GitHub signs them; that is about an hour after a merge. A launch before that
builds them on the server. `deploy.sh images RELEASE --ready-only` says whether they are there, and builds
nothing; of a version that this server has built already it says so, and does not ask GitHub. `MARKX_READY_IMAGES=off` in `/etc/markx/compose.env` makes the server always build. What
`BUILT HERE` can say:

| Words | What it means |
| --- | --- |
| GitHub has no images of this commit, has not signed them, keeps them closed, or did not answer | The checks have not passed yet or did not pass; the packages are not open to everybody yet (below); or GitHub, or the way to it, had a bad moment. When it stays so for hours although "Images" is green and the packages are open, look into it |
| NOT PROVED that GitHub built them from this commit on main | GitHub's program looked at the proof and said no: what lies there under this name was not built by the workflow "Images" on `main` from this commit. **Look into it:** it should never happen |
| they could not be fetched | The proof was right; the way for the images was too slow or broke off |
| they are for another kind of machine than this one | GitHub builds for the usual kind (`linux/amd64`), and the server is of another |
| GitHub's program for the proof could not be fetched | GitHub did not answer, or gave another file than the known one |
| the code here is not exactly one commit | A file was changed by hand, or another commit is checked out than the one that is deployed |
| MARKX_READY_IMAGES=off | It is switched off in `/etc/markx/compose.env` |

The same version, started once more, keeps the images that it has.

**"Images" on GitHub** is red when another check of the commit failed: then no images are kept. When that check was started again and passed, open "Images" and press "Re-run all jobs". A yellow note "The images are
still closed" means that the packages wait to be opened:

The three packages are open to everybody since the first day (31 December 2026). If GitHub ever has one closed, its
owner opens it once: on github.com, the owner's profile,
"Packages", each of the three (`markx-marketplace/api`, `/web`, `/backup`), "Package settings", "Change
visibility", "Public". Nothing in them is secret: they hold the code of this public repository.

**The front door's settings.** `deploy.sh status` says whether it runs with those of the
code on the server, with others, or that nobody can tell. A rollback, too, gives it those of
the code that lies there at that moment. What it reads is a copy in
`/etc/markx/proxy-settings`; change nothing there. Somebody who starts every service by hand
with `docker compose up` gives it the settings of the code without trying them, and `status`
then says UNKNOWN: use `deploy.sh`. Settings that nginx accepts but that leave the front door
unwell (its own health page on port 8081 is gone, say) end in a safe stop: correct them in
the code, and deploy again.

If it stops before step 6, nothing after the failing step ran and the old
release is still running untouched; a failed migration (step 6) changes
nothing either. **After step 6** the database is migrated, and a failure in
steps 7 to 9 is handled at once (D-103): the last working release runs
again, automatically, when it truly accepts the migrated database (checked
with `MARKX_ALLOW_NEWER_SCHEMA` forced off, whatever `api.env` says); otherwise the
API, the worker and the web app are stopped (a safe stop, recorded in
`/etc/markx/deploy-halted`, shown by `deploy.sh status`) and the script
prints what to do. Either way `deploy` exits with an error.
`rollback.md` ("When a deployment fails after its migration") explains both.

## When the site does not answer

GitHub looks every half hour and opens an issue, "MarkX does not answer" (D-143). It names
what failed. From the outside to the inside:

1. **Open the site on a phone with mobile data.** If it opens, wait for the next look.
2. **Does the browser speak of a certificate?** Then `tls-certificates.md`, not this list.
3. **Does the server run?** The provider's console says so (Google Cloud: Compute Engine,
   VM instances). Stopped: start it. The containers start by themselves; give them five
   minutes.
4. **Sign in to the server** and ask what runs:

   ```bash
   cd /opt/markx && sudo infra/production/deploy.sh status
   ```

   **Does it say THE LAST DEPLOYMENT HALTED?** Then the API, the worker and the pages were
   stopped on purpose. Start nothing by hand: `rollback.md`, "A deployment halted".
5. **See every container, also a stopped one,** and why it stopped:

   ```bash
   sudo docker ps -a
   ```

   ```bash
   sudo docker logs --tail 100 NAME
   ```

   - **Only the worker fails:** buyers can order, but no message goes out and no deadline is
     kept. `sudo docker restart` and the name of the container with `worker` in it.
   - **The API is not ready:** open `/api/v1/healthz/ready` of the site in a browser. It says
     which of three it is: `database`, `storage` (the files), or `schema`. `schema` after a
     new version: the version and the database do not fit; go to `rollback.md`.
   - **The home page fails and the API answers:** the container with `web` in its name.
   - **Nothing answers and all are healthy:** the proxy, or the provider's firewall.
6. **The disk is full?** See below.
7. **It began with a new version?** Go back to the one before: `rollback.md`.
8. Restore a backup only when the data itself is lost or damaged, and only with the
   founder's written approval (`backup-and-restore.md`).

## The disk is nearly full

The staff group is told when less than 3 GB, or less than a tenth, of the
server's disk is free (`deploy.sh watch`, D-133), and `deploy.sh deploy` refuses
to begin. A full disk stops the database, and the shop with it.

1. `df -h` and `docker system df` say what takes the room.
2. The images of all but the last three releases go by themselves after each
   deployment (D-137). `deploy.sh status` names the release that runs; keep it
   and the one before it, for a rollback. Remove another one by its own name: `docker image rm markx/api:RELEASE markx/web:RELEASE
   markx/backup:RELEASE`. What the builds left behind goes with
   `docker builder prune`.
3. **Never** `docker volume rm`, `docker volume prune`, `docker system prune
   --volumes` or `docker compose down -v`: the database is a volume.
4. `/var/backups/markx/minutes` holds what waits for the backups' store (D-198). It empties itself when Google
   answers and the backup service runs: look at that first. Remove nothing there by hand.
5. If that is not enough, the disk is too small. Making it larger costs money:
   the founder decides.

## The first deploy

The same command. PostgreSQL creates the three MarkX roles from
`postgres.env` on its empty volume; every migration is pending, and the
preflight accepts that. **A real first deploy cannot pass today**: the API
refuses to start without a real SMS provider (F-11), real buckets (F-01)
and the picture CDN's domain (F-15), by design.
