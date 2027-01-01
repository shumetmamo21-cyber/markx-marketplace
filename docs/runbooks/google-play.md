# The app on your phone, and in Google Play (D-204)

For the founder, on a phone. Everything here is prepared; nothing was sent to Google. **Part 1 costs nothing and can be done today.** Parts 2 to 6 begin with 25 US dollars that Google asks for once: that is your decision.

**How sure this is:** the pages of Google could not be opened from where this was written; the names of the buttons come from searches of 31 December 2026 and 1 January 2027, and nobody has walked through it. If a button has another name, take the one that means the same. If you are not sure, stop and give a session a picture of what you see.

**Before parts 2 to 6:** MarkX should have its own domain (`the-domain.md`) and its last name (`the-new-name.md`). The name of the package can never change, and a new address means a new file for the store.

## Part 1: the trial on your own phone

1. On the phone open GitHub in the browser, signed in, and there this repository.
2. Tap **Actions**, then **The app** in the list, then **Run workflow**. Leave the field empty. Tap the green **Run workflow**.
3. Wait five minutes, load the page again and tap the newest run. It must have a green tick.
4. Scroll down to **Artifacts** and tap **trial**. The phone loads `trial.zip`.
5. Open the phone's **Files**, tap `trial.zip`, **Extract**, then `trial.apk`.
6. The phone says that apps from this place are not allowed. Tap **Settings**, switch on **Allow from this source**, go back, and tap **Install**. If Google asks whether to scan it, let it.
7. Open MarkX among your apps.

**It is right when** the site opens in a window of its own. Above it stands a bar with the address: that is so until step 9. To look at: sign in; search; order from the test shop; say yes to news; press a link to MarkX in Telegram. In the app no digital product is for sale; in the phone's browser it is.

8. To take the bar away: on the page of the run in GitHub, above "Artifacts", stands one line that begins with `trial.`. Copy it.
9. In MarkX's staff area: **Settings**, type `app`, "Which apps are MarkX's own", paste the line, save. Ten minutes later take the app off the phone, install it again (step 5), and open it: the bar is gone.

Each trial has a key of its own. So a newer one goes onto the phone only after the older one was taken off, and it has another line for step 9. When you are done, take the line out of the setting.

## Part 2: the account at Google

1. Decide: **as a person** or **as a company**. As a person everybody sees your legal name and the country, and twelve people must test for two weeks. As a company everybody sees its name, address and phone number; it needs a D-U-N-S number first; nobody has to test. `docs/google-play/rules.md` says more.
2. Open `play.google.com/console/signup` in the browser, signed in with the Google account that shall own the app for ever. Use the one that owns the server, and see that its two-step sign-in is on.
3. Choose what you decided, and follow the page: the name that people see (MarkX's), your legal name and address, an email address for Google, **another one for users** (everybody sees it), a phone number.
4. Pay 25 US dollars with a card that works abroad.
5. Google asks for your identity card. Take the photos in daylight. It answers in some days.
6. As a person: install **Google Play Console** from the store, sign in, and tap **Verify** where it asks whether you have an Android phone.

## Part 3: the file, signed with your own key

1. Choose the name of the package: your domain backwards and `app` behind it. For `example.com` it is `com.example.app`. Small letters, no sign but the dot. **It can never change.** Write it down.
2. In GitHub: **Actions**, **The app**, **Run workflow**, and put that name into the field. Tap **Run workflow**.
3. When it has its green tick, tap **for-the-store** under "Artifacts". The phone loads `for-the-store.zip`. Do not unpack it.
4. Open `shell.cloud.google.com`, signed in with the same Google account. Tap the three dots, **Upload**, and choose `for-the-store.zip`.
5. Paste this line and press Enter:

   ```bash
   curl -fsSLo sign.sh https://raw.githubusercontent.com/shumetmamo21-cyber/markx-marketplace/main/infra/google-play/sign.sh && bash sign.sh for-the-store.zip
   ```

6. It makes your key, signs the file and says `DONE`. The key stays in your Google account, in the folder `markx-app-key`. It is shown to nobody and sent nowhere. **Google empties Cloud Shell when it was not opened for 120 days**, so keep a copy: three dots, **Download**, type `markx-app-key/upload.p12`, and again `markx-app-key/word`. Put both where your recovery key is. If they are ever lost, Google can give the app a new one: in the store's console, "App signing", "Request upload key reset".
7. Three dots, **Download**, type `app-for-google-play.aab`.

## Part 4: the page in the store and the forms

Open `play.google.com/console`. All texts and answers are ready: `docs/google-play/store-page.md` and `data-forms.md`.

1. **Create app**: the name, English, App, Free. Tick both lines at the end.
2. **Grow**, **Store presence**, **Main store listing**: paste the short and the long text in English; add `icon-512.png`, `large-picture.png` and the six pictures `en-1` to `en-6`. Save.
3. At the top **Manage translations**, **Add your own translation**, **Amharic**: the Amharic texts and `am-1` to `am-6`. Save.
4. **Store settings**: category Shopping; the email address for users; the site.
5. **Policy**, **App content**: go through every form from the top.
   - Privacy policy: the site's address and `/en/rules/privacy`. It must be published first.
   - Ads: no. Data safety, content rating, money: from `data-forms.md`.
   - Who it is for: 18 and older.
   - **Access:** "All or some functionality is restricted". Make an account in MarkX just for this, with an email address and a password, order something with it from the test shop, and give Google both, in English. Never your own account.
   - Health, government, news: no.

## Part 5: twelve people test

Only for an account as a person. Ask fifteen people, so that twelve remain: each needs an Android phone and a Google account.

1. In the console: **Testing**, **Closed testing**, **Create track**, any name.
2. **Testers**, **Create email list**: the Google addresses of the fifteen. Save.
3. **Countries**: Ethiopia, and where else a tester lives.
4. **Create new release**, **Upload**, `app-for-google-play.aab`. Google asks about the key: take **Use Google-generated key** ("Play App Signing").
5. Under "Release notes" write `First test.` and in Amharic `የመጀመሪያ ሙከራ።`. **Next**, **Save**, **Send for review**. Google looks at it for some days.
6. Then **Setup**, **App signing**: there stands "SHA-256 certificate fingerprint" under **App signing key certificate**. In MarkX's settings (part 1, step 9) put the name of the package, a space and that line. Without it the app shows the bar with the address, and links do not open it.
7. Under **Testers** copy the link ("Join on Android") and send it to the fifteen in Telegram: open it, tap **Become a tester**, then **Download it on Google Play**. **Nobody may leave the test for 14 days.**
8. Look each day: **Closed testing** says how many take part. Ask them to use it, and write down what they say: Google asks about it.
9. After 14 days: **Dashboard**, **Apply for production**. Answer in your own words what was tested and what you changed.

## Part 6: a new version

The site changes without the app. A new file is needed only when the name, the icon or the address of the site changes, or once a year when Google asks for a newer Android: part 3 from step 2, then **Create new release**. Google takes it only with a larger number, which GitHub gives by itself.

**The day of the domain and the day of the new name:** the app opens the old address until the new file is in the store. Keep the old address leading to the new one.
