# The day of the new name

The name stands in one place, `brand/name.json` (D-196; `brand/README.md`). On the day you give the name, a session changes that one place, and you do three small things by hand on your phone.
It can be the same day as the day of the domain: first the name, then the domain.

## 1. What you give

| | What | An example | The rule |
| --- | --- | --- | --- |
| 1 | The name in Latin letters | `Abuvo Telisk` | 2 to 14 signs, one or two words, letters only, no numbers |
| 2 | The same name in Amharic letters | `አቡቮ ተሊስክ` | As people will say it, in letters only |
| 3 | Two capital letters for the numbers of orders | `AT` | Any two letters. New orders are then called `AT-7K3F9Q`. Avoid O and I: they look like numbers |
| 4 | One of the three signs, or none | "the bag" | `docs/design/logo-proposals/`. Without a choice the tick stays |

Before you give it, look on your phone whether somebody has it already: in Telegram (search the name), in Google Play, and as a web address. Whether it is free as a trade name in Ethiopia is your own legal check.

**A name that is also an ordinary word** (ገበያ, አዲስ ሱቅ) works everywhere, but it is harder to protect: people read it as a word, a shop called "የገበያ ሱቅ" would be refused, and no check can tell any more whether a text
means the word or the name. The session's first command says so when it is one. A made-up word, or one that stands in no text of ours, has none of this.

**The message to send to a new session:**

> The new name is: Latin …, Amharic …, letters for orders …, sign …. Do what `docs/runbooks/the-new-name.md` says, part 2, and merge when every check has passed.

## 2. What the session does

1. From the latest `main`, on a branch of its own, in `apps/api`:
   `uv run python ../../brand/make.py name --latin "…" --amharic "…" --short …`
   This is the one change. It moves the old name to `earlier`, and makes the copies for the programs, all icons and the picture of a link. With `--article an` or `a` when the name is not said as it is written ("a unicorn").
   When it says that the name is an ordinary word too, go on; tell the founder in the end. The same command corrects a spelling or the two letters later: what was in use before stays known.
2. For another sign: copy the chosen file over `brand/sign.svg`, and run `make.py` once more.
3. Take the pictures of the guide for shops again, because the header stands in them: start the site on the session's machine as `.github/workflows/journeys.yml` does, then
   `node e2e/selling-guide.mjs draw` in `apps/web`, on a fresh demo database. `brand/guide-pictures.json` says for which name they were taken, and a check fails until they fit.
   When the name, or a part of it, is that of a shop in the demo data (Merkato, Selam), the demo cannot be made, because no shop may have our name: give that shop another name in `apps/api/scripts/seed_demo.py` first.
4. Remove `apps/web/node_modules/.vitest-cache` if it is there: it keeps the messages with the name of before. Run the tests, open the pull request, and merge it when everything has passed. The check "Another name" walks through every page and message and finds the old name nowhere.

## 3. What you do by hand

**The launch.** When "Images" is green on GitHub, start the launch as always: the line stands in `docs/DEPLOYMENT.md`, "Launching on the Google Cloud server". Its last lines begin with the new name. If the old name still stands in something that people typed (a setting, a published rule), it says where;
`sudo /opt/markx/infra/production/deploy.sh old-name` says it again at any time.

**The bot** (3 minutes). Its name and its picture change; everybody stays connected.

1. Open Telegram and search **@BotFather** (with the blue tick). Press **Start** if it asks.
2. Send `/setname`. Press the name of your bot. Type the new name and send it.
3. Send `/setuserpic`. Press your bot. Send the picture `icon-512.png` of the new version (the session gives it to you).
4. Send `/setdescription`, press your bot, and send one sentence: what people read before they press Start.
5. Send `/setabouttext`, press your bot, and send a short line: it stands on the bot's page.
6. Open your bot and send `/start`. The answer has the new name.

**Google's watch** (3 minutes). Its alarm still says the old name. Make the visit to Google Cloud once more (`one-visit-to-google-cloud.md`) and say `y` only at step 2, "monitor": it makes the alarm again with the new name and removes the old one.

**The mailbox** (2 minutes). The name beside the address comes from the new version by itself. If the mailbox shows its own name to people, change that too:

1. On your phone open the browser, go to **myaccount.google.com** and sign in with the mailbox's address.
2. Press **Personal info**, then **Name**, then the pencil. Type the new name. Press **Save**.
3. To see it: on MarkX open Settings, or ask for a new password on a test account, and read whom the email is from.

**Staff.** Whoever has an authenticator app keeps using the entry that is there. It keeps its old title in the app; press and hold it to rename it. The codes stay right.

**The rules.** If the terms or the privacy notice are published, open the staff area, **Rules**. Each draft already has the new name. Read it, choose the day from which it holds, and publish it. Everybody with an account is told once.

## 4. The bot's address (@…)

What `/setname` changes is the name people see. The address of the bot, the one with **@** that ends in `bot`, is something else: **Telegram says that it cannot be changed after the bot was made** (its page
"Telegram Bot Features", read through a search on 31 December 2026; the page itself could not be opened here). Look at the address of your bot: if the old name stands in it, you either leave it so, or you make a new bot.

**Is a new bot worth it?** Only if the old address must go. A new bot starts without anybody:

| Who | What happens |
| --- | --- |
| A shop or a buyer who is connected | MarkX still knows who they are, but Telegram does not let the new bot write to somebody who has not pressed **Start** in it. The first message does not arrive. From then on their news come by email, where they confirmed an address, and their account says "open the bot and press Start", with the way to the new one. After one press everything comes again |
| Somebody who signs in with Telegram | It goes on working: Telegram gives the same number for a person to every bot. The new bot opens, and they press Start on the way |
| A guest who keeps an order in Telegram | Gets no more news there until they open the link of the order again and keep it once more |
| The rider's link, the emails, the website | Nothing changes |
| MarkX's staff, and you | Press Start in the new bot at once, so that the morning message and the news of orders reach you |

So with a new bot: tell the shops one day before, in the old one, and leave the old bot as it is for some weeks. How: @BotFather, `/newbot`, and then the token goes into the server as in step 5 of `one-visit-to-google-cloud.md`.

## 5. What keeps the old name, on purpose

- **The numbers of orders that were given** (`MX-…`). They work for ever: in an address, in the search of staff, in the bot and on a bill.
- **What was said and agreed before:** messages that lie in somebody's Telegram or mailbox, bills in the past months' files, rules in the version that people agreed to.
- **No shop may take the old name,** nor the new one.
- **What only engineers see:** the repository on GitHub, the programs, the settings (`MARKX_…`), the containers and the stores at Google.

## 6. Back again

The same command with the name before. It becomes the name again and leaves the list of earlier ones; orders that were given meanwhile keep their numbers and go on working. The pictures of the guide are taken again as well (part 2, step 3). Do part 3 once more too: the bot, Google's watch and the mailbox do not go back by themselves.
