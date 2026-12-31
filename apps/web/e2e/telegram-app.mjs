// Telegram's app, played, for the journeys that open MarkX inside Telegram (D-202). It opens a page as
// Telegram does: with start-up data that is signed with the bot's token (a test-only one), in a page of
// its own that has Telegram's one call to the outside, `TelegramWebviewProxy.postEvent`. What the page
// asks for is answered as Telegram's documents have it. Nothing is sent to Telegram, and nothing here
// proves how one of its real apps behaves.
import { createHmac, randomInt } from 'node:crypto';
import { execFileSync } from 'node:child_process';

import { BASE, expect, watch } from './phone.mjs';

const { MARKX_TELEGRAM_BOT_TOKEN: TOKEN, MARKX_TELEGRAM_BOT_USERNAME: BOT, MARKX_TELEGRAM_WEBHOOK_SECRET: SECRET } = process.env;
if (!(TOKEN && BOT && SECRET)) throw new Error("set MARKX_TELEGRAM_BOT_TOKEN, MARKX_TELEGRAM_BOT_USERNAME and MARKX_TELEGRAM_WEBHOOK_SECRET to the API's test-only values");
export { BOT };
const API = process.env.MARKX_API_ORIGIN || 'http://127.0.0.1:8000';
const PYTHON = { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' };
let updateId = randomInt(1_000_000_000);

export const python = (code, ...args) => execFileSync('uv', ['run', 'python', '-c', code, ...args.map(String)], PYTHON);

/** What Telegram says of the bot when it is asked: whether its Mini App is there. */
export const prepared = (ready) => python(`
import sys
from datetime import UTC, datetime
from markx.accounts.models import TelegramAppState
from markx.core.db import session_scope
ready, now = sys.argv[1] == "yes", datetime.now(UTC)
with session_scope() as db:
    db.merge(TelegramAppState(id=1, ready=ready, username=sys.argv[2], ready_since=now if ready else None, looked_at=now))
`, ready ? 'yes' : 'no', BOT);

/** What the bot has sent to one Telegram account, the oldest first. */
export const sentTo = (telegram) => JSON.parse(python(`
import json, sys
from markx.notifications.push import read_dev_push_outbox
print(json.dumps([one for one in read_dev_push_outbox() if one["telegram_id"] == int(sys.argv[1])]))
`, telegram));

/** Telegram delivers something to the bot. */
export async function telegramSends(from, message) {
  const body = { update_id: ++updateId, message: { message_id: 1, date: Math.floor(Date.now() / 1000), from: { id: from.id, is_bot: false, first_name: from.name }, chat: { id: from.id, type: 'private' }, ...message } };
  const answer = await fetch(`${API}/api/v1/telegram/webhook`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': SECRET }, body: JSON.stringify(body) });
  expect(answer.status === 200, `webhook answered ${answer.status}`);
  return answer.json();
}

/** The start-up data for one person, signed as Telegram signs it. */
export function startUp(who, { start, mayWrite = false, at = Date.now() } = {}) {
  const fields = {
    auth_date: String(Math.floor(at / 1000)),
    query_id: `AAH${randomInt(1e9)}${randomInt(1e9)}`,
    user: JSON.stringify({ id: who.id, first_name: who.name, language_code: who.language ?? 'am', ...(mayWrite ? { allows_write_to_pm: true } : {}) }),
    ...(start ? { start_param: start } : {}),
  };
  const text = Object.keys(fields).sort().map((key) => `${key}=${fields[key]}`).join('\n');
  const secret = createHmac('sha256', 'WebAppData').update(TOKEN).digest();
  return new URLSearchParams({ ...fields, hash: createHmac('sha256', secret).update(text).digest('hex') }).toString();
}

/** One of Telegram's apps with one person in it. `says` is what they answer to Telegram's own
 * questions; `asked` is everything that the page has told Telegram. */
export async function telegramApp(browser, who, { version = '8.0', platform = 'android', says = {}, ...more } = {}) {
  const context = await browser.newContext({ viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true, ...more });
  context.setDefaultTimeout(15_000);
  const asked = [];
  const app = { context, asked, who, says: { write: 'allowed', phone: 'sent', number: '251911223344', place: null, ...says } };
  await context.exposeBinding('telegramHears', async ({ page }, event, data) => {
    asked.push([event, data]);
    const answer = (name, body) => page.evaluate(([n, b]) => window.Telegram.WebView.receiveEvent(n, b), [name, body]);
    if (event === 'web_app_request_write_access') {
      if (app.says.write === 'allowed') await telegramSends(who, { write_access_allowed: { from_request: true } });
      await answer('write_access_requested', { status: app.says.write });
    }
    if (event === 'web_app_request_phone') {
      await answer('phone_requested', { status: app.says.phone });
      if (app.says.phone === 'sent') await telegramSends(who, { contact: { phone_number: app.says.number, first_name: who.name, user_id: who.id } });
    }
    if (event === 'web_app_request_location') await answer('location_requested', app.says.place ? { available: true, ...app.says.place } : { available: false });
  });
  await context.addInitScript(() => {
    if (window.top !== window) return;
    // Telegram's page has no "share", and refuses the clipboard on some phones.
    Object.defineProperty(navigator, 'share', { value: undefined, configurable: true });
    window.TelegramWebviewProxy = { postEvent: (event, data) => void window.telegramHears(event, JSON.parse(data)) };
  });
  /** Telegram opens an address of MarkX, in a page of its own each time. */
  app.open = async (address, how = {}) => {
    const page = await context.newPage();
    watch(page, who.name);
    const launch = new URLSearchParams({ tgWebAppData: startUp(who, how), tgWebAppVersion: version, tgWebAppPlatform: platform, tgWebAppThemeParams: '{}' });
    const url = new URL(address, BASE);
    if (how.start) url.searchParams.set('tgWebAppStartParam', how.start);
    await page.goto(`${url}#${launch}`);
    return page;
  };
  /** Somebody presses a link t.me/<bot>?startapp=… */
  app.press = (link, how = {}) => {
    const url = new URL(link);
    expect(url.hostname === 't.me' && url.pathname === `/${BOT}`, `no link that opens the bot's app: ${link}`);
    return app.open('/tg', { ...how, start: url.searchParams.get('startapp') });
  };
  app.last = (event) => asked.filter(([name]) => name === event).at(-1)?.[1];
  /** The last of these calls that is as it should be. A call reaches this journey a moment after the
   * page made it, so it is waited for; null when it does not come. */
  app.told = async (event, right = () => true, ms = 5_000) => {
    for (const end = Date.now() + ms; ; await new Promise((go) => setTimeout(go, 50))) {
      const one = asked.findLast(([name, data]) => name === event && right(data));
      if (one) return one[1] || {};
      if (Date.now() > end) return null;
    }
  };
  return app;
}

/** The entry has done its part: the page is another one now. */
export const goneOn = (page) => page.waitForURL((url) => !/^\/(?:am\/|en\/)?tg$/.test(url.pathname) && !url.hash.includes('tgWebAppData'));
