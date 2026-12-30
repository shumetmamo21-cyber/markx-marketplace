// A guest typed a wrong address (D-174): the link that went there ends at once, and every other goes on.
// In a real browser against a running API (8000), web app (3000) and a play mail server, filled by
// scripts/seed_demo.py (DEMO data), as e2e/keep-order.mjs, which says what it needs:
//
//   MARKX_TELEGRAM_WEBHOOK_SECRET=test-only node e2e/wrong-address.mjs [screenshot-folder]
//
// 1. The order goes to a wrong address, the goods are packed, and somebody there opens the link and sees
//    the code for the door.
// 2. The guest corrects the address on the page that is open. That page says what is true then and shows a
//    new code; the first link opens nothing any more, and the one that was copied goes on.
//    A third address is the last one (D-190): the page says so before it is sent, and afterwards that no
//    other is possible.
// 3. Another order: "This is not mine" ends the link too, and the guest's page, which stood open, has a new
//    code as soon as it is looked at again.
//
// English and Amharic, axe, 320 pixels, letters twice as large. Names and addresses are made up.
import { randomBytes, randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { playMailServer } from './mail.mjs';
import { accessible, BASE, caller, expect, findOffers, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const API = process.env.MARKX_API_ORIGIN || 'http://127.0.0.1:8000';
const SECRET = process.env.MARKX_TELEGRAM_WEBHOOK_SECRET;
expect(SECRET, 'set MARKX_TELEGRAM_WEBHOOK_SECRET to the test-only value the API was started with');
const shots = process.argv[2];
let updateId = randomInt(1_000_000_000);
/** Somebody in Telegram presses "Start" with this. */
async function starts(telegram, payload, lang) {
  const from = { id: telegram, is_bot: false, first_name: 'Journey', language_code: lang };
  const answer = await fetch(`${API}/api/v1/telegram/webhook`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': SECRET }, body: JSON.stringify({ update_id: ++updateId, message: { message_id: 1, date: Math.floor(Date.now() / 1000), from, chat: { id: telegram, type: 'private' }, text: `/start ${payload}` } }) });
  expect(answer.status === 200, `the webhook answered ${answer.status}`);
  return (await answer.json()).text;
}
const LANGS = ['am', 'en'];
const words = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const button = (part, name) => part.getByRole('button', { name, exact: true });
const links = (one) => Object.fromEntries([...one.html.matchAll(/<a href="([^"]+)"[^>]*>([^<]*)</g)].map(([, to, label]) => [label, to.replaceAll('&amp;', '&')]));

const mail = await playMailServer();
const news = () => [...mail.deliver(), ...mail.deliver()];
const browser = await chromium.launch();
try {
  const open = async (who) => {
    const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
    watch(page, who);
    return page;
  };
  const done = async (answer, what) => {
    const { status, body } = await answer;
    expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
    return body;
  };
  const checked = async (page, label) => {
    await accessible(page, label);
    await page.setViewportSize({ width: 320, height: 640 });
    await fits(page, `${label}, 320 pixels`);
    await page.setViewportSize(PHONE.viewport);
    await letters(page, 2);
    await fits(page, `${label}, letters twice as large`);
    await letters(page, 1);
  };
  /** The whole page in one picture, with the menu of a phone below it and not across it. */
  const shot = async (page, name, lang) => {
    if (!shots) return;
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await page.setViewportSize({ width: size.width, height: await page.evaluate(() => document.documentElement.scrollHeight) });
      await page.waitForTimeout(300);
      await page.screenshot({ path: `${shots}/wrong-address-${name}-${device}-${lang}.png` });
    }
    await page.setViewportSize(PHONE.viewport);
  };
  const region = (page) => main(page).locator('[data-keep-order]');
  /** The code for the door, as the page of the order shows it; none is an empty text. */
  const codeOn = async (page) => (await main(page).innerText()).match(/(?<!\d)\d{6}(?!\d)/)?.[0] ?? '';

  // One browser for each shop: while a shop runs out of what is ordered here, the next one sells it.
  const shops = {};
  const shopOf = async (store) => {
    if (!shops[store]) {
      const shop = await open(`the shop ${store}`);
      await shop.goto(`${BASE}/en/sign-in?next=/en/cart`);
      await signIn(shop, SHOPS[store]);
      await shop.waitForURL(`${BASE}/en/cart`);
      const own = (await caller(shop)('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === store);
      shops[store] = { asShop: caller(shop), seller: own.seller_id };
    }
    return shops[store];
  };
  /** An order of a guest that went to a wrong address, and is packed. */
  const orderOf = async (lang) => {
    const run = `${randomInt(1e7, 1e8)}`;
    const guest = await open(`the guest (${lang})`);
    await guest.goto(`${BASE}/${lang}`);
    const asks = caller(guest);
    const { store, offers } = await findOffers(asks, (own) => own.slice(0, 1));
    const area = (await done(asks('GET', '/api/v1/delivery/zones'), 'the areas')).find((zone) => zone.areas.length).areas[0];
    await done(asks('PUT', `/api/v1/cart/items/${offers[0].id}`, { quantity: 1 }), 'the cart');
    const details = { recipient_name: `Demo Guest ${run}`, phone: `0911${run.slice(0, 6)}`, delivery_area_id: area.id, landmark: 'Behind the demo mall', driver_notes: null };
    const deliveries = [{ store_slug: store, method: 'seller_rider' }];
    const quote = await done(asks('POST', `/api/v1/checkout/guest/quote?lang=${lang}`, { guest: details, deliveries }), 'the quote');
    const order = await done(asks('POST', `/api/v1/checkout/guest?lang=${lang}`, { guest: details, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-wrong-address-${randomBytes(9).toString('hex')}` }), 'the order');
    const own = `${BASE}/${lang}${order.tracking_path.replace('/api/v1', '')}`;
    await guest.goto(own, { waitUntil: 'networkidle' });
    const k = words[lang].keep, wrong = `wrong.${run}@example.com`;
    await button(region(guest), k.email).tap();
    await region(guest).locator('input[name=email]').fill(wrong);
    await button(region(guest), k.send).tap();
    await region(guest).getByText('w•••', { exact: false }).waitFor();
    const { asShop, seller } = await shopOf(store);
    const id = new URL(own).pathname.split('/').at(-1);
    const part = (await done(asks('GET', `/api/v1/track/${id}${new URL(own).search}`), 'the order')).seller_orders[0].id;
    for (const step of ['confirm', 'ready']) await done(asShop('POST', `/api/v1/seller/${seller}/orders/${part}/${step}`, {}), step);
    const mails = news().filter((one) => one.to === wrong);
    expect(mails.length === 2, `${mails.length} emails went to the wrong address`);
    const [, first] = Object.entries(links(mails.at(-1))).find(([, to]) => to.includes('/track/'));
    const [, notMine] = Object.entries(links(mails.at(-1))).find(([, to]) => to.includes('#n.'));
    return { guest, own, run, first, notMine, asks };
  };

  for (const lang of LANGS) {
    const k = words[lang].keep;
    // 1. Somebody else has the link, and sees the code.
    const { guest, own, run, first } = await orderOf(lang);
    const stranger = await open(`whoever got the email (${lang})`);
    await stranger.goto(first, { waitUntil: 'networkidle' });
    const seen = await codeOn(stranger);
    expect(/^\d{6}$/.test(seen), 'the first link shows no code, so there is nothing to protect');
    expect(await button(region(stranger), k.correct).count() === 0, 'whoever got the email can send the order elsewhere');

    // They keep it in a Telegram too, from there. The guest reads of it, and that it would end.
    const toTheBot = async (page) => new URL(await region(page).getByRole('link', { name: k.telegram }).getAttribute('href')).searchParams.get('start');
    const theirs = randomInt(810_000_000, 819_000_000), start = await toTheBot(stranger);
    expect((await starts(theirs, start, lang)).includes('MX-'), 'the bot does not keep it');

    // 2. The guest corrects it, on the page that is open. The same address once more changes nothing.
    await guest.goto(own, { waitUntil: 'networkidle' });
    await button(region(guest), k.correct).tap();
    await region(guest).locator('input[name=email]').fill(`wrong.${run}@example.com`);
    await button(region(guest), k.send).tap();
    await region(guest).locator('form').waitFor({ state: 'detached' });
    await region(guest).getByText(k.telegramByEmail).waitFor();
    expect(await region(guest).getByText(k.corrected).count() === 0, 'the page says "Corrected" where nothing was');
    await stranger.reload({ waitUntil: 'networkidle' });
    expect(await codeOn(stranger) === seen, 'the link ended with the same address');
    await button(region(guest), k.correct).tap();
    await region(guest).getByText(k.first).waitFor();
    await checked(guest, `correcting the address (${lang})`);
    await shot(guest, 'correct', lang);
    await region(guest).locator('input[name=email]').fill(`right.${run}@example.com`);
    await button(region(guest), k.send).tap();
    await region(guest).getByText(k.corrected).waitFor();
    await region(guest).getByText(k.newCode).waitFor();
    expect(await region(guest).getByText(k.telegramByEmail).count() === 0, 'the Telegram from the email did not end');
    expect(!(await starts(theirs, start, lang)).includes('MX-'), 'the bot keeps it with a link that has ended');
    await guest.waitForFunction((old) => !document.querySelector('main').innerText.includes(old), seen);
    const now = await codeOn(guest);
    expect(/^\d{6}$/.test(now) && now !== seen, `the page shows the code ${now}`);
    await checked(guest, `the address is corrected (${lang})`);
    await shot(guest, 'corrected', lang);
    await stranger.reload({ waitUntil: 'networkidle' });
    expect(!(await stranger.locator('body').innerText()).match(new RegExp(`${seen}|${now}|${run}`)), 'the first link still opens the order');
    await checked(stranger, `the link has ended (${lang})`);
    await shot(stranger, 'ended', lang);
    const copied = await open('who has the copied link');
    await copied.goto(own, { waitUntil: 'networkidle' });
    expect(await codeOn(copied) === now, 'the link that was copied does not go on');
    const [good] = news().filter((one) => one.to === `right.${run}@example.com`);
    const [, second] = Object.entries(links(good)).find(([, to]) => to.includes('/track/'));
    await copied.goto(second, { waitUntil: 'networkidle' });
    expect(await codeOn(copied) === now, 'the link to the right address does not work');
    console.log(`${lang}: the link to the wrong address ends at once, every other goes on, and the code is a new one`);

    // The third address is the last (D-190).
    await button(region(guest), k.correct).tap();
    await region(guest).getByText(k.last).waitFor();
    await checked(guest, `the third address (${lang})`);
    await shot(guest, 'third', lang);
    await region(guest).locator('input[name=email]').fill(`third.${run}@example.com`);
    await button(region(guest), k.send).tap();
    await region(guest).getByText(k.noMore).waitFor();
    await region(guest).getByText(k.corrected).waitFor();
    expect(await button(region(guest), k.correct).count() === 0, 'a fourth address is offered');
    await checked(guest, `no other address (${lang})`);
    await shot(guest, 'no-more', lang);
    expect(news().some((one) => one.to === `third.${run}@example.com`), 'nothing went to the third address');
    console.log(`${lang}: the third address is the last one, and the page says so`);

    // 3. "This is not mine".
    const another = await orderOf(lang);
    await stranger.goto(another.first, { waitUntil: 'networkidle' });
    const old = await codeOn(stranger);
    await another.guest.goto(another.own, { waitUntil: 'networkidle' });
    expect(await codeOn(another.guest) === old, 'the two pages show two codes');
    // This guest keeps it in a Telegram of their own, which nobody takes away from the email's page.
    expect((await starts(randomInt(820_000_000, 829_000_000), await toTheBot(another.guest), lang)).includes('MX-'), 'the bot does not keep it');
    const refused = await starts(theirs, await toTheBot(stranger), lang);
    expect(!refused.includes('MX-') && refused.includes(lang === 'en' ? 'another Telegram' : 'በሌላ ቴሌግራም'), `the bot: ${refused}`);
    await stranger.goto('about:blank');
    await stranger.goto(another.notMine);
    await button(main(stranger), words[lang].orderEmails.notMineButton).tap();
    await main(stranger).getByText(words[lang].orderEmails.notMine).waitFor();
    await checked(stranger, `this is not mine (${lang})`);
    await shot(stranger, 'not-mine', lang);
    await stranger.goto(another.first, { waitUntil: 'networkidle' });
    expect(await codeOn(stranger) === '', 'after "This is not mine" the link still opens the order');
    // The guest's page stood open, and is looked at again: it shows the new code, not only that there is one.
    await another.guest.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await region(another.guest).getByText(k.newCode).waitFor();
    await another.guest.waitForFunction((was) => !document.querySelector('main').innerText.includes(was), old);
    const fresh = await codeOn(another.guest);
    expect(/^\d{6}$/.test(fresh) && fresh !== old, 'after "This is not mine" the code is the old one');
    await region(another.guest).getByText(k.newCode).waitFor();
    console.log(`${lang}: "This is not mine" ends the link too`);
    await Promise.all([guest, stranger, copied, another.guest].map((page) => page.context().close()));
  }
  nothingElseWentWrong([]);
  console.log('A WRONG ADDRESS: ALL PASSED');
} finally {
  mail.stop();
  await browser.close();
}
