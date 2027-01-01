# One visit to Google Cloud / አንድ ጉብኝት ወደ ጎግል ክላውድ (D-152)

For the founder, on a phone. Amharic first, English below it. What the architect needs stands
at the end.

---

## አማርኛ

**ምን ያስፈልግዎታል፦** ስልክዎ፤ የጎግል መለያዎ (ማርክኤክስ ያለበት)፤ ወረቀትና እስክሪብቶ፤ 1 ሰዓት ያህል። አዲስ
የቴሌግራም ቶከንና አዲስ App password ካለዎት፣ እነሱም (ከታች «እርምጃ 5»)።

**መጀመሪያ አርክቴክትዎ አዲሱን የማርክኤክስ ስሪት ሰርቨሩ ላይ ያድርግ፦** እርምጃ 5 የድሮ ስሪት የሌለውን ትዕዛዝ
ይጠቀማል።

### እንዴት ይጀመራል

1. በስልክዎ አሳሽ **https://shell.cloud.google.com** ይክፈቱ፤ በጎግል መለያዎ ይግቡ።
2. ጥቁር ሰሌዳ ይከፈታል። **Authorize** ብሎ ከጠየቀ ይጫኑት።
3. ይህን አንድ መስመር ይቅዱ፣ ይለጥፉ፣ Enter ይጫኑ፦

```bash
cd ~ && echo "አንድ አፍታ / one moment" && rm -rf markx-visit && until curl -fsS --fail-early -m 10 --create-dirs --output-dir markx-visit --remote-name-all https://raw.githubusercontent.com/shumetmamo21-cyber/markx-marketplace/main/{infra/production/google_visit{,_server}.py,brand/name.json}; do echo "አሁንም እየሞከርኩ ነው / still trying"; sleep 2; done && python3 markx-visit/google_visit.py
```

   ወዲያውኑ «አንድ አፍታ» ይላል፤ በጥቂት ሰከንዶች ውስጥ «ሰላም!» ይላል። ኔትወርኩ ከተቋረጠ «አሁንም እየሞከርኩ ነው»
   ይላል፤ ከአንድ ደቂቃ በላይ ይህንኑ ከደጋገመ ሰሌዳውን ይዝጉና ቆይተው እንደገና ይሞክሩ።
4. ጉብኝቱ ጎግልን ከመጠየቁ በፊት ይነግርዎታል። ጎግል በራሱ መስኮት ፈቃድ ከጠየቀ **Authorize** ይጫኑ፤ በኋላም እንደገና
   ከጠየቀ ያንኑ ይጫኑ።
5. ከእያንዳንዱ እርምጃ በፊት ይጠየቃሉ፦ `y` = አዎ፣ `n` = አይ (ይለፈው)፣ `x` = ዝጋ። ከዚያ Enter።

ከ10 ሰከንድ በላይ የሚወስድ ነገር ሁሉ «አሁንም እየሠራሁ ነው» ይላል፤ ሰሌዳውን አይዝጉት። ስልኩ እንዳይተኛ ያድርጉ። ከተቋረጠ ያንኑ መስመር እንደገና ይለጥፉ፤ የተሠራው አይበላሽም።

### ሌላ የጎግል መለያ ከተከፈተ

ጉብኝቱ የትኛው መለያ እንደተከፈተ ይናገራል። ማርክኤክስ በሌላ መለያ ውስጥ ከሆነ ይህን አድራሻ በዚያው አሳሽ ይክፈቱ፣ ትክክለኛውን
መለያ ይምረጡ፣ እዚያ በሚከፈተው ጥቁር ሰሌዳ ላይ ያንኑ መስመር እንደገና ይለጥፉ፦
**https://accounts.google.com/AccountChooser?continue=https://shell.cloud.google.com**

### ምን ይጠየቃሉ

| እርምጃ | ምን ያደርጋል | ምን ይጠየቃሉ | ዋጋ |
| --- | --- | --- | --- |
| 1. ሥዕሎች | ማንም ሰው ሥዕልን ይከፍታል፤ ዝርዝሩን ግን እንግዳ ሰው አያይም | `y` ብቻ | ከአንድ የአሜሪካ ሳንቲም በታች |
| 2. ጠባቂ | ጎግል ጣቢያዎን በየ5 ደቂቃው ያያል፤ ሁለት ጊዜ ካልተሳካ ኢሜይል ይልካል | የኢሜይል አድራሻዎ፤ የሙከራ ኢሜይሉ ደርሶ እንደሆነ | ነጻ |
| 3. ቁልፍ | የምትኬዎቹ መክፈቻ ቁልፍ ወደ ጎግል Secret Manager ይገባል፤ በወረቀት ይጽፉታል፤ ከዚያ ከሰርቨሩ ላይ ይነሳል | ቁልፉ ይታይ እንደሆነ፤ ከወረቀቱ 8 ቡድኖች፤ ከሰርቨሩ ይጥፋ እንደሆነ | እስከ 6 ሚስጥሮች ነጻ፤ ከዚያ በወር 0.06 ዶላር |
| 4. ሙከራ | የቅርቡ ምትኬ እዚህ ተከፍቶ ይመለሳል፤ ከዚያ ይጠፋል | `y` ብቻ | ለእያንዳንዱ GB እስከ 0.12 ዶላር ሊሆን ይችላል |
| 5. ሚስጥሮች | አዲስ የቦት ቶከንና አዲስ App password | ሁለቱን ይለጥፉ (አይታዩም)፤ Enter ብቻ = የድሮው ይቆያል | ምንም |
| 6. አድራሻው | ለድረ-ገጹ የራሱ ስም፦ ከጠየቀዎት በኋላ ብቻ ይገዛል፣ ወደ ሰርቨሩ ይመራል፣ ድረ-ገጹም ወደዚያ ይዛወራል ([የአድራሻው ቀን](the-domain.md)) | ስሙ፤ ይገዛ እንደሆነ ሁለት ጊዜ፤ ጎግል ስለ ባለቤቱ የሚጠይቀው | ስሙ በዓመት፣ ጎግል የሚያሳየውን ያህል (.com 12 ዶላር)፤ በወር 0.20 ዶላር |
| 7. ኢሜይል | ኢሜይሎች ከራሱ አድራሻ፣ በማንኛውም የኢሜይል አገልግሎት | አገልግሎቱ የሚያሳያቸው መስመሮች፣ የመግቢያ ስምና የይለፍ ቃል | በጎግል ምንም |

**እርምጃ 3፦** ቁልፉ አንድ ጊዜ ብቻ ይታያል፦ 17 ቡድኖች፣ እያንዳንዳቸው 4 ምልክቶች (0-9 እና A-F)። ብቻዎን ይሁኑ።
ወደ ኋላ ለመመለስ `b` ይጻፉ። `MARKX-BACKUP-SIGNER-1` ብሎ የሚጀምረው መስመር ሚስጥር አይደለም፤ ለአርክቴክትዎ ይላኩት።
በወረቀት ይጻፉት፤ **ፎቶ ወይም ስክሪንሾት አያንሱ**፤ ለማንም አይላኩት። ወረቀቱን ከስልክዎ ርቆ በተቆለፈ ቦታ ያስቀምጡ።
ወረቀቱና Secret Manager ሁለቱም ከጠፉ **ማንም ምትኬዎቹን ሊከፍት አይችልም**።

**እርምጃ 5፣ ከመጀመርዎ በፊት፦**

- የቴሌግራም ቶከን፦ በቴሌግራም **@BotFather** ይክፈቱ፣ `/revoke` ይላኩ፣ የማርክኤክስን ቦት ይምረጡ። አዲሱን ቶከን
  ይቅዱ። የድሮው ወዲያውኑ መሥራት ያቆማል፤ ስለዚህ አዲሱን ቶሎ እዚህ ይለጥፉ።
- App password፦ **https://myaccount.google.com/apppasswords** ይክፈቱ (ኢሜይሎቹን በሚልከው መለያ)፤ አዲስ
  ይሥሩ፤ 16ቱን ፊደላት ይቅዱ። የድሮውን የሚሰርዙት አዲሱ ከሠራ በኋላ ነው።

### አንድ እርምጃ ካልተሳካ

የተቀየረው ይመለሳል፤ `MARKX-VISIT` ብሎ የሚጀምር **አንድ መስመር** ይታያል። እሱን ቀድተው ለአርክቴክትዎ ይላኩ፤
ሚስጥር አልያዘም። የሚቀጥለው እርምጃ ይቀጥላል።

---

## English

**What you need:** your phone; your Google account (the one MarkX is in); paper and a pen; about
one hour. If you have them, a new Telegram token and a new app password (see "Step 5" below).

**First let your architect put the newest version of MarkX on the server:** step 5 uses a
command that an older version does not have.

### How to start

1. In your phone's browser open **https://shell.cloud.google.com** and sign in with your Google
   account.
2. A black board opens. If it asks **Authorize**, press it.
3. Copy this one line, paste it, and press Enter:

```bash
cd ~ && echo "አንድ አፍታ / one moment" && rm -rf markx-visit && until curl -fsS --fail-early -m 10 --create-dirs --output-dir markx-visit --remote-name-all https://raw.githubusercontent.com/shumetmamo21-cyber/markx-marketplace/main/{infra/production/google_visit{,_server}.py,brand/name.json}; do echo "አሁንም እየሞከርኩ ነው / still trying"; sleep 2; done && python3 markx-visit/google_visit.py
```

   At once it says "one moment", and within a few seconds "Hello!". When the network
   breaks it says "still trying"; if it repeats that for more than a minute, close the board and
   try again later.
4. The visit tells you before it asks Google. If Google asks for your permission in a window of
   its own, press **Authorize**; should it ask again later, press the same.
5. You are asked before every step: `y` = yes, `n` = no (leave it out), `x` = close. Then Enter.

Whatever takes longer than ten seconds says "still working": do not close the board. Keep the
phone awake. If it is cut off, paste the same line again; nothing that was done is
spoiled by doing it twice.

### When another Google account is open

The visit says which account is open. If MarkX is in another one, open this address in the same
browser, choose the right account, and paste the same line again on the black board that opens
there: **https://accounts.google.com/AccountChooser?continue=https://shell.cloud.google.com**

### What you will be asked

| Step | What it does | What you are asked | Price |
| --- | --- | --- | --- |
| 1. Pictures | Everybody may open a picture; a stranger may not list them | only `y` | less than one US cent |
| 2. Monitor | Google opens your site every 5 minutes and sends an email when it fails twice | your email address; whether the test email has arrived | free |
| 3. Key | The key that opens the backups goes into Google's Secret Manager, onto your paper, and then off the server | whether to show it; 8 groups from your paper; whether to take it off the server | free up to 6 secrets, then 0.06 US dollars a month |
| 4. Test | The newest backup is opened and restored here, and then removed | only `y` | may be up to 0.12 US dollars for each GB |
| 5. Secrets | A new bot token and a new app password | paste both (they are not shown); only Enter = keep the old one | nothing |
| 6. The domain | A name of the site's own: bought only after you say so, led to the server, and the site moves there ([the day of the domain](the-domain.md)) | the name; twice whether to buy it; what Google asks of an owner | the name each year what Google shows (.com 12 US dollars); 0.20 a month |
| 7. Email | Emails from that name, with any mail service | the lines that the service shows, its user name and password | nothing at Google |
| 8. Google | People sign in with Google ([the taps before it](signing-in-with-google.md)) | the two words that Google shows | nothing |

**Step 3:** the key is shown once only: 17 groups of 4 signs (0-9 and A-F). To go back one group,
type `b`. The line that begins with `MARKX-BACKUP-SIGNER-1` is not secret: send it to your
architect. For the key itself be alone. Write it on
paper; **take no photo and no screenshot**, and send it to nobody. Lock the paper away, not with
your phone. If the paper and Secret Manager were both lost, **nobody could ever open the backups**.

**Step 5, before you begin:**

- The Telegram token: in Telegram open **@BotFather**, send `/revoke` and choose MarkX's bot. Copy
  the new token. The old one stops at once, so paste the new one here soon.
- The app password: open **https://myaccount.google.com/apppasswords** with the account that
  sends the emails; make a new one; copy the 16 letters. Remove the old one only after the new one
  works.

### When a step does not succeed

What was changed is put back, and **one line** that begins with `MARKX-VISIT` appears. Copy it to
your architect; it holds no secret. The next step goes on.

---

## For the architect

**State:** tested against stand-ins only (`apps/api/tests/deployment/test_d152_google_visit.py`:
every single call of every step fails once, refused and lost), and step 4 with a real backup,
the real drill and the real `record-drill` (`apps/api/tests/standins/a_real_drill_visit.py`, in CI).
**It has never met the real Google.** Every `gcloud` command was read on Google's own pages on
24 December 2026 and is accepted, as far as its form goes, by Google's own `gcloud` 594.0.0.

| Step | What it leaves in the project |
| --- | --- |
| 1 | On the pictures bucket `allUsers` has `roles/storage.legacyObjectReader`, and no more `objectViewer`. When the step fails, the old role is back and the new one stays beside it |
| 2 | Two uptime checks, two alert policies and one email channel, each with the label `markx=visit`. An alert opens when the newest look failed from more than one of three regions for 10 minutes: the second failed round in a row |
| 3 | Two secrets in `europe-west3`: `markx-recovery-<time>`, the key file's one line, and `markx-signer-public-<time>`, the signer's public key, without which no restore begins (not secret; keep the line the founder sends you, too) |
| 4 | Nothing. The result is in MarkX's own `backup_runs` |
| 5 | New lines in `/etc/markx/api.env`, the token's file, and a new secrets copy |
| 6 | The address `markx-server-address` (the server's number, reserved), a Cloud DNS zone `markx-<name>` with two lines of kind A, the registration in Cloud Domains; on the server `MARKX_DOMAIN` and what `domain.sh` writes. Read in the reference of `gcloud` 594 on 31 December 2026 and tried with stand-ins only (`tests/deployment/test_d197_the_visit.py`) |
| 7 | The lines of the mail service in the same zone; the `MARKX_EMAIL_…` lines in `/etc/markx/api.env` |

- **What the line loads (D-160):** `google_visit.py` and `google_visit_server.py`, about 110 KB,
  from `main` on GitHub. The first one knows the other by its SHA-256 and does not begin when they
  do not fit. The test restore fetches the code of the server's release for itself, only
  `apps/api` and `infra`. At the end the folder `markx-visit` is gone.
- **The key from the paper.** On the recovery machine, in the repository:

  ```bash
  python3 infra/production/google_visit.py paper-to-key ~/markx-recovery/recovery.key
  ```

  It asks for the 17 groups (the last one is made from the others and shows a wrong sign) and
  writes the file that `drill` and `restore` read. The file from
  Secret Manager needs no such step: `gcloud secrets versions access latest --secret=markx-recovery-<time>`.
- **Reading only (step 4).** The drill runs with the founder's right to read, but never holds it:
  it speaks to an address on Cloud Shell itself that passes on questions about the backup bucket
  and refuses everything else. The code is the release that runs on the server, so that the drill
  and `record-drill` agree. The staff sign-in of the drill (BK-5) is not part of it.
- **The connection to the server** is `gcloud compute ssh ubuntu@markx-server` with a key made for
  this visit that ends after 12 hours. When the ordinary way is closed, Google's own tunnel (IAP) is
  tried. **UNKNOWN:** whether port 22 is open to Cloud Shell; when `server_not_reached` comes back
  for every step, look at the firewall first. Nothing stays on the server. What it began there it ends,
  also when the phone is cut off: new secrets are proven, or the old ones are back.
- **Why the paper matters beside Secret Manager:** it is the one copy that no account at Google
  can change.
- **To take the monitor away:** `gcloud monitoring policies list`, `gcloud monitoring uptime
  list-configs`, and delete what has the label `markx=visit`, the policies first.
- **When the site gets its own domain,** do step 2 again: it makes the looks at the new address and
  removes the old ones.
- **After a new recovery key** (`backup-and-restore.md`, "Rotating keys") do step 3 again. Older
  copies stay in Secret Manager as long as any backup needs them.

**UNKNOWN until it is tried:** whether Cloud Shell works well in a phone's browser; whether
Google's "Authorize" question comes more than once; whether Google's page for choosing an account
leads back to Cloud Shell in every phone's browser; how fast each change is known everywhere
(the script waits, and proves); how Google counts Cloud Shell's reading of the backup bucket.
