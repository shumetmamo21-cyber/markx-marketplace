# MarkX: ready to launch on the Google Cloud server

**For the founder, 2 December 2026.** Decision record: `docs/DECISIONS.md`,
D-111. **Nothing was deployed and nothing was paid for:** no server was
reached, and no account, bucket, certificate or paid resource was made.
Everything was tested with stand-ins (programs that play Google, Telegram
and Let's Encrypt).

## What changed, and the proof

### 1. Files and backups in Google Cloud Storage, with no key

MarkX now keeps its files and its backups in Google Cloud Storage, signed in
as the server's own Google account. There is no key anywhere; MarkX refuses
one.

- **Backups:** your rule is in. The backup bucket's rule "keep every file at
  least 30 days" (yours keeps them 44) is accepted in place of Amazon's
  object lock, and a bucket without such a rule is refused. Before every
  backup, MarkX also asks Google that the server cannot delete a backup or
  remove that rule. A backup is never written over: when an old copy would
  not be kept long enough, the file goes up again under a new name.
- **Proof:** 30 tests for files and 32 for backups, against a stand-in for
  Google. A whole backup (database and files) was made into the stand-in's
  bucket and restored, every file identical. The rehearsal (below) made a
  checked backup under the 44-day rule.
- **One thing is missing on the server: a bucket for pictures.** MarkX keeps
  public product pictures apart from private documents (the blueprint, F.6;
  the settings refuse one bucket for both), so it needs a third, public
  bucket. The launch stops before changing anything and prints the three
  commands that make it (F-31: a small storage cost, your approval).

### 2. Shop logos and gate photos through the web server (R17-1)

They now pass with the same size limit as every other upload. **Proof:** a
test that fails if any upload route is ever missing again; the rehearsal
sent 5 MB to both (MarkX itself answered) and 25 MB (the web server refused
it, as for every upload).

### 3. The "are you a person" check is off (PROVISIONAL)

One setting switches it off on the real server. MarkX says so loudly, in
English and Amharic, every time it starts, on the staff Operations page and
in `deploy.sh status`. When the check is on, a fake check is still refused.
**Proof:** 8 tests for MarkX's server and 2 for `deploy.sh`; the web app's
new tests (9, with the address of item 4); the rehearsal.

### 4. No domain: 35-234-81-91.sslip.io, with a real certificate

No settings check, certificate step, picture address or Telegram setup
refuses this address; tests prove each. Let's Encrypt is asked without an
email address, and never twice for a certificate that is not yet due.

### 5. One launch script

`infra/production/launch.sh`: it takes the code from main, makes MarkX's own
passwords and keys once, reads the bot token from its root-only file, sets
the address, gets the certificate, starts MarkX, connects Telegram, runs the
checks and prints a short summary in English and Amharic. **Proof:** the
rehearsal ran it twice (19 checks passed): the second run changed nothing,
and neither printed a secret. The rehearsal found one real problem in it
(the code it fetched was readable by the administrator only, so MarkX could
not read itself); it is fixed.

### Every new message is in English and Amharic

The launch's steps, its stops and its whole summary (each line is said
again in Amharic), the new settings refusals, the Telegram setup, the
warnings that the check is off. Tests check it. Log lines meant for
engineers stay in English, as all of MarkX's logs.

## The exact launch command

First, once: put the bot token in its file, and make the pictures bucket
(both explained in `docs/DEPLOYMENT.md`, "Launching on the Google Cloud
server"). Then, on markx-server, as the ubuntu user:

```bash
sudo bash -c 'test -d /opt/markx/.git || git clone --quiet --branch main https://github.com/shumetmamo21-cyber/markx-marketplace.git /opt/markx; /opt/markx/infra/production/launch.sh'
```

## Tests

- The whole API test suite: 2,347 passed, 0 failed (before the change:
  2,249; the difference is the 98 new tests).
- The web app: lint, types, 240 unit tests, the production build: passed.
- The production rehearsal: 161 passed, 0 failed.
- 98 new API tests and 9 new web tests. Every one fails on the old code (or
  cannot even load there, because what it tests did not exist). No existing
  test or check was changed or weakened.
- Memory in the rehearsal, at rest: about 490 MB in use; the limits add up
  to 1,984 MB, which fits the 2 GB server with its 4 GB of swap.

## The pull request

**[Pull request #19](https://github.com/shumetmamo21-cyber/markx-marketplace/pull/19).**
Its first runs (CI #197 and Browser journeys #73) passed everything except
the secret scan. The scan was right: a made-up password in one test did not
say "not a real secret" in the value itself, as this project's rule asks. I
relabelled it in the change that first brought it and rewrote this branch's
own last five commits once (the code is otherwise identical; no scan rule
was changed). The next run then found a new security warning, published in
between, about a small tool that only developers' computers use (a Windows
problem in `cross-spawn`, reached through the code checker eslint). A fixed
version existed; I read its code before taking it, and it is in. The runs on
the pull request's last commit, the merge and main's checks come after this
document was written: they are in the copy of this report sent to you.

## What needs you

1. **F-31:** the pictures bucket (the launch prints the commands).
2. **F-19 and F-32:** the backup recovery key must leave the server after the
   launch (every summary reminds you), and where a restore will run.
3. **F-33:** on a shared sslip.io address another website could plant
   cookies in your visitors' browsers; a real domain ends that and the
   certificate limit.
4. Confirm or change the five PROVISIONAL values (P-111-1 to P-111-5),
   including the check being off.

## UNKNOWN until the launch runs

Whether Let's Encrypt issues a certificate for an sslip.io name on the day
(sslip.io shares one weekly limit); whether your project allows a public
bucket; whether the server's access scopes allow writing to storage (the
launch checks and says so); how much memory MarkX uses under real traffic.
