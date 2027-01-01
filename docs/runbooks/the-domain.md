# The day of the domain

From this day the site stands at a name of its own, such as `abuvo.com`, instead of `35-234-81-91.sslip.io` (D-197). You do it on your phone, in about an hour. It can be the same day as the day of the new name
(`the-new-name.md`): first the name, then the domain. Nobody loses anything: every old link leads to the same page at the new address.

**Whoever is signed in signs in once more** on that day, buyers, shops and staff: a browser keeps each address apart. A cart that somebody filled without an account is empty at the new address. So choose a quiet hour, such as early in the morning.

## 1. Before you begin

1. The newest version of the site is on the server (start the launch as always). The visit says so when it is not, and changes nothing.
2. You know the name. Say it to three people and let them write it down: a name that is written in two ways brings people to somebody else.
3. You have a card in your Google Cloud account. A name costs once a year what Google shows: .com, .net and .org 12 US dollars (Google's page, 31 December 2026). **Google does not list .shop, .africa or .et:** buy such a name somewhere else, and answer `n` in tap 5 below.

## 2. The name, and the site moves (20 minutes)

1. Open **https://shell.cloud.google.com** in your phone's browser and sign in with your Google account.
2. Paste the one line of [one-visit-to-google-cloud.md](one-visit-to-google-cloud.md) and press Enter.
3. Say `n` at each step until **6 / 8, the domain**. There say `y`.
4. It asks whether the server's number shall be yours for good. Say `y`: it costs what it costs today, about 3.65 US dollars a month. Without that the number goes to somebody else when the server is stopped once, and your name leads nowhere.
5. Type the name, and `y` when it is spelled right. Then: **`y`** when you buy it here (or have it here already), **`n`** when you bought it somewhere else.
   - **`y`:** it says whether the name is free and what it costs each year. After your `y` it asks what Google wants to know of an owner: name, email, phone, street, city, region, postal code (Enter when you have none) and country (`ET`). That goes only to Google. Then it asks once more, with the price, and only after that `y` it is bought.
   - **`n`:** it shows two lines. Open the page of whoever sold you the name, find **DNS**, and write them there exactly so. Then press Enter.
6. The server now moves the site. When it says "The site is at https://…", open it on your phone.
7. It asks about search engines. Say `n` until there are real shops and products; you can come back for it.
8. Type `2` and do the step "monitor" once more: Google's watch still looks at the old address.

**Within 15 days press the link in Google's email** ("verify your email address"), or the name is switched off.

**"The site has not moved yet"** is no harm: it works where it was, and the line says why.

| It says | What to do |
| --- | --- |
| … leads nowhere yet | A new name can take some hours until everybody knows it. Do step 6 again later; nothing is bought twice |
| … leads to another number | At whoever sold you the name another line of kind A or AAAA stands for it. Remove it |
| … is led from another place | The name is yours, and its lines are read elsewhere. Say `y`: the visit leads it here. Lines for email that stand at the other place count no more then |
| … does not work now | Google has switched the name off or is still asking you something: look at its email, and at the page that the visit names |
| a move … was broken off before | Nothing to do: it is first put back as it was, and then done anew |
| Let's Encrypt gave no certificate | Do step 6 again in an hour. When it stays so for a day, send the line to your architect |

## 3. What cannot follow by itself

| What | Who does it |
| --- | --- |
| **Look from outside** (GitHub) | A session: "The site is at https://… now: change `MARKX_SITE` in `.github/workflows/outside-check.yml`." Until then it is answered at the old address and says nothing wrong |
| **Google's monitor** | You, tap 8 above |
| Links on your own cards, in your Telegram group, on Facebook | You, when you like: the old ones lead to the new address |
| QR codes that shops have printed | Nobody: they go on working |
| The bot | Nobody: the server tells Telegram the new address by itself |
| **News on phones** (D-203) | **Each person, once more.** A phone says yes to one address, and a new address is another place for it. From that day no phone hears anything by itself: news go to Telegram and by email, as before. Each person presses "Yes, tell me here" again, on an order, on the account page or on the first page of a shop. **Tell your shops on that day:** "Open MarkX at the new address, sign in, and press *Yes, tell me here* on your first page." |
| The icon on a home screen (D-203) | Each person, when they like: the old icon opens the old address, which leads to the new one, with the line of the browser above it. Take it off and put the new one there |
| MarkX inside Telegram | You, when you like: give @BotFather the new address (`inside-telegram.md`, "When the address of the site changes"). Until then the old one leads on |

## 4. Email from the new address (30 minutes, and some days of waiting)

Until this is done email goes on from the mailbox as today.

1. Open an account at a mail service. The report of D-197 compares three. Amazon SES (you have an account at AWS): open **SES**, region **Frankfurt (eu-central-1)**, **Create identity**, **Domain**, type your name, **Easy DKIM**. It shows three lines of kind CNAME.
2. **Ask for real sending.** At SES: **Account dashboard**, **Request production access**. Say what you send (news of orders, links to a new password), to whom (your own customers who ordered or signed up), and the address of the site. Amazon answers first within about four days. Before that it sends only to addresses that you have proven to it.
3. Make the sign-in for sending: at SES **SMTP settings**, **Create SMTP credentials**. It shows a user name and a password once. Leave that page open.
4. Go to Cloud Shell as above and do step **7 / 8, email**. Choose the service, and press Enter for its mail server (or type the one that the service shows you). Paste the lines of tap 1, one after the other, as `name CNAME value`; the visit writes them, and with them the lines SPF and DMARC. Then the address that emails shall come from (such as `hello@abuvo.com`), the user name and the password, and last your own address for the test.
5. It sends a test email to you. Look in the inbox and in the spam folder. When the service refuses, the old mailbox is back at once.
6. On the site, in the staff area, **Settings**: `email.reply_to` is the address where people's answers go, one that somebody reads. `email.daily_total` is how many emails a day your service allows you. With Gmail it stays at 399; with a higher number the parts for orders and for confirmations grow with it.

Whether everybody can see that these emails are genuine (SPF, DKIM, DMARC) the site looks at itself. The page **Before real customers**, mark 2, names the line that is missing, as it has to be written. Where a line that begins with the same word (`v=spf1`) stands already, the visit joins the two into one: two of them count as none, and whoever sent emails from this name before still does (D-206).

**Back to Gmail:** do step 7 again and choose `5`. Give the Gmail address and a new app password (https://myaccount.google.com/apppasswords). It is tried with a test email like everything else; when it does not go out, the mail service stays. Then, on the site under **Settings**, put `email.daily_total` back to 399 and empty `email.reply_to`. The lines at the name stay as they are.

**Signing in with Google** is the next thing that needs the domain: [signing-in-with-google.md](signing-in-with-google.md).

## 5. Open it for search engines

When there are real shops and products: the visit once more, step 6. The name is there already, the number too; say `y` when it asks about search engines. It holds only at the domain.

## 6. Going back

In Cloud Shell, one line:

```bash
gcloud compute ssh ubuntu@markx-server --zone=europe-west3-a --project=project-4a51597a-225e-4707-8f3 --command="sudo MARKX_COMPOSE_ENV=/etc/markx/compose.env /opt/markx/infra/production/deploy.sh domain none"
```

The site is at the address before, and the domain leads there as long as you own it. `domain NAME` in place of `domain none` moves it to the domain again. Should the server have got another number meanwhile, it first asks for a certificate for that address; when it gets none, the site stays where it is and the line says so.

## 7. To know

- **The name is renewed each year by itself, and paid for.** In Google's page "Cloud Domains" you can stop that. A name that is given up is bought by strangers within days, and every old link then leads to them. So keep it for good.
- **From one domain to another:** the same step with the other name. The first domain then leads nowhere, unless you tell your architect to keep it.
- **For the architect:** one setting, `MARKX_DOMAIN` in `/etc/markx/compose.env`. `deploy.sh domain` says where the site is, `domain NAME`, `domain none` and `domain apply` change it (`infra/production/domain.sh`); each launch does `apply`. The old address has the second certificate, in `tls/other`. `deploy.sh search-engines open|closed` is the word for search engines.
- **Not verified:** nothing of this was tried with the real Google, Let's Encrypt or a real mail service. It was tried with stand-ins, and the move itself with the real front door, database and programs in the rehearsal.
