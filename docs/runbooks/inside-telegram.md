# MarkX inside Telegram: your taps at @BotFather (D-202)

For the founder, on a phone. **Ten minutes, once, no money.** Do it after the version with D-202 is on the server and the launch said that all is well. Before that, and
as long as you do nothing here, every link leads to the site in the browser as today.

You need: Telegram on the phone, signed in with the account that made MarkX's bot; the bot's name (`MARKX_TELEGRAM_BOT_USERNAME`); the address of the site.

**How sure this is:** Telegram's own pages could not be opened from where this was written. The names of the buttons are those that Telegram's documents and three guides gave in a search on
31 December 2026. If a button has another name today, take the one that means the same.

## The taps

1. Open Telegram. In the search field type `@BotFather` and open the one with the blue tick.
2. Type `/mybots` and send it. Tap your bot.
3. Tap **Bot Settings**.
4. Tap **Configure Mini App**.
5. Tap **Enable Mini App**.
6. BotFather asks for an address. Send the site's address with `/tg` behind it, for example `https://35-234-81-91.sslip.io/tg`. No other sign behind it.
7. BotFather says that it is done. **Leave everything else as it is:** no token is made anew, and the menu button needs nothing: MarkX sets it itself.
8. Wait ten minutes. MarkX asks Telegram every ten minutes whether the bot is prepared, and changes its links then.

## How you see that it works

1. Open your bot's chat. At the bottom left, beside the field, a button with MarkX's name has appeared. **That is the sign that MarkX knows.** Tap it: MarkX opens inside Telegram.
2. You are signed in at once if your Telegram is connected to your account. If not, you look around, and nobody asks you anything before you order or press "Sign in".
3. In MarkX open a shop, "Share", "Share on Telegram", and send it to "Saved messages". The link begins with `t.me/`. Tap it: the shop opens inside Telegram.
4. Send `/offers` to the bot with the account of a shop, make the price list, and tap a product in it.
5. Order something from the test shop: the news of the order comes into the chat. **You yourself see no question about writing:** the bot may write to you already. Telegram asks "Allow … to write to you?" only a person who has never used the bot, at their first order with an account. To see it, let somebody do steps 3 and 5 whose Telegram has never opened the bot.
6. Do the same once on an iPhone and once in Telegram on a computer. **On `web.telegram.org`** you see one button instead, "Open in my browser". That is right.

What to look at with care, because nobody could try it on a real phone yet: "Take my number from Telegram" in the address of an order; "Use the place where I am now"; "Send it to me in this chat" under a shop's QR code;
"Copy"; a phone number to call; the photo of a product; Telegram's Back arrow. **If MarkX says "This page does not know your Telegram" right after Telegram opened it,** that phone tells the page that another site led there: write that down too. If one does not work, write down which phone and what you saw, and send it to a session.

## Switching it off

In the staff area: "Settings", type `Telegram`, "Links in Telegram … open MarkX inside Telegram", switch it off. Within ten minutes all new links lead to the site again and the button beside the chat goes. Links that were given
before still open.

At @BotFather: "Bot Settings", "Configure Mini App", **Disable Mini App**. Then the old `t.me/…?startapp=…` links only open the bot's chat, so prefer the setting.

## When the address of the site changes

After `deploy.sh domain NAME` do steps 1 to 4 again and give the new address (`https://NAME/tg`). Where the Mini App is on already, the button for the address may have another name (perhaps "Edit Mini App URL"; UNKNOWN): take the one that speaks of the address or URL. Until you do, the old address leads on to the new one, so nothing stops in between. When the bot itself is another one, all taps are
done for the new bot; links with the old bot's name then open the old bot (`the-new-name.md`).

## For an engineer

`markx/inside/links.py` asks `getMe` for `has_main_web_app` and sets the menu button (`setChatMenuButton`); the last answer stands in `telegram_app_state`. By hand on the server:
`docker compose … exec -T api python -m markx.ops.telegram_setup webhook` asks at once and prints "inside Telegram: ON". What a page and Telegram say to each other: `apps/web/src/lib/telegram-bridge.ts`.
