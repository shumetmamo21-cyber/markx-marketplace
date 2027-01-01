// A shop's own posts become its goods (D-210), on a 360-pixel phone in a real browser against a running
// API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data). The journey plays Telegram: it
// passes posts on to the webhook with the test-only secret, and lays their photos where the worker of a
// rehearsal looks for them.
//
//   MARKX_TELEGRAM_WEBHOOK_SECRET=… MARKX_DEMO_TOTP_SECRET=… node e2e/posts.mjs [screenshot-folder]
//
// 1. Before: the page says how posts are brought.
// 2. Six posts are passed on at once: an album, one in sizes, one with two prices, one without a photo, a
//    greeting, and one that is there twice. One answer comes.
// 3. The page shows the drafts; what holds for all is said once; one press puts up what is complete.
// 4. The one with two prices is put right with one press on the right price, and goes up too.
// 5. The text of a post, pasted into the form, fills it in.
// 6. Another shop brings a post of the same channel: staff look at both.
// Every page in English and in Amharic, by axe, no wider than the phone, also with letters twice as large.
import { execFileSync, spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { mkdirSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';

import { messages } from './name.mjs';
import { accessible, atField, BASE, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const API = process.env.MARKX_API_ORIGIN || 'http://localhost:8000';
const SECRET = process.env.MARKX_TELEGRAM_WEBHOOK_SECRET;
expect(SECRET, 'set MARKX_TELEGRAM_WEBHOOK_SECRET to the test-only value the API was started with');
const WORDS = { en: messages('en'), am: messages('am') };
const p = WORDS.en.posts;
const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key]);
const RUN = randomInt(1e5, 1e6);
const CHANNEL = -1_001_000_000_000 - RUN;
const PROJECT = new URL('../../api/', import.meta.url);
const python = (code, ...args) => execFileSync('uv', ['run', '--no-sync', 'python', '-c', code, ...args], { cwd: PROJECT, encoding: 'utf8' }).trim();
const FILES = join(dirname(python('from markx.notifications.push import dev_push_outbox_path; print(dev_push_outbox_path().resolve())')), 'telegram-files');
mkdirSync(FILES, { recursive: true });

const browser = await chromium.launch();
const open = async (who) => {
  const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  page.setDefaultTimeout(15_000);
  watch(page, who);
  return page;
};
const look = async (page, name, lang, part) => {
  await accessible(page, `${name} (${lang})`);
  await fits(page, `${name} (${lang})`);
  await letters(page, 2);
  await fits(page, `${name} (${lang}), letters twice as large`);
  await letters(page, 1);
  if (!shots) return;
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    if (part) await part.evaluate((element) => element.scrollIntoView({ block: 'start' }));
    else await page.evaluate(() => scrollTo(0, 0));
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${shots}/posts-${name}-${device}-${lang}.png` });
  }
};
const picture = async (page, colour) => Buffer.from(await page.evaluate(async (fillStyle) => {
  const canvas = Object.assign(document.createElement('canvas'), { width: 500, height: 400 });
  const pen = canvas.getContext('2d');
  pen.fillStyle = '#eef3f0'; pen.fillRect(0, 0, 500, 400);
  pen.fillStyle = fillStyle; pen.beginPath(); pen.roundRect(150, 40, 200, 320, 30); pen.fill();
  return [...new Uint8Array(await (await new Promise((go) => { canvas.toBlob(go, 'image/png'); })).arrayBuffer())];
}, colour));
/** One turn of the worker. Four seconds lie between two turns of the same job (`posts.fetch_photos`). */
async function work() {
  await new Promise((go) => { setTimeout(go, 4_500); });
  const worker = spawnSync('uv', ['run', '--no-sync', 'python', '-m', 'markx.worker', '--once'], { cwd: PROJECT, encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${`${worker.stdout}${worker.stderr}`.slice(-600)}`);
}
let number = RUN * 100;
/** One message of a post, as Telegram hands it over. */
const passOn = async (telegram, post, { words, photo, album } = {}) => {
  const id = ++number;
  const message = {
    message_id: id, date: Math.floor(Date.now() / 1000), from: { id: telegram, is_bot: false, first_name: 'Journey' }, chat: { id: telegram, type: 'private' },
    forward_origin: { type: 'channel', date: 1_790_000_000, message_id: post, chat: { id: CHANNEL, type: 'channel', title: 'ሰላም ስልክ', username: 'selam_mobile_demo' } },
    ...(photo ? { photo: [{ file_id: photo, file_unique_id: `u${photo}`, width: 500, height: 400, file_size: 9000 }] } : {}),
    ...(album ? { media_group_id: `${RUN}${album}` } : {}), ...(words ? { [photo ? 'caption' : 'text']: words } : {}),
  };
  const answer = await fetch(`${API}/api/v1/telegram/webhook`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': SECRET }, body: JSON.stringify({ update_id: id, message }) });
  expect(answer.status === 200, `the webhook answered ${answer.status}`);
  return answer.json();
};
/** The account of a shop is connected to this Telegram, as after the code of the account page; or to the one that
 * an earlier journey has connected it to, which never changes. */
const connect = (userId, telegram) => Number(python(`import sys
from sqlalchemy import text
from markx.core.db import session_scope
with session_scope() as db:
    its = db.scalar(text("select bound_telegram_id from users where id = :u"), {"u": sys.argv[1]}) or int(sys.argv[2])
    db.execute(text("update users set telegram_id = :t, bound_telegram_id = :t, telegram_linked_at = coalesce(telegram_linked_at, now()) where id = :u"), {"u": sys.argv[1], "t": its})
print(its)`, userId, String(telegram)));
const signedIn = async (who, slug) => {
  const page = await open(who);
  await page.goto(`${BASE}/en/sign-in`);
  await signIn(page, SHOPS[slug]);
  await page.waitForURL((url) => !url.pathname.includes('sign-in'));
  const call = caller(page);
  const me = (await call('GET', '/api/v1/me')).body;
  return { page, call, me, sellerId: me.sellers.find((one) => one.store_slug === slug).seller_id };
};

// 1. Before any post has come.
const shop = await signedIn('shop', 'merkato-mobile');
const TELEGRAM = connect(shop.me.id, 7_210_000_000 + RUN);
const at = (lang) => `${BASE}/${lang}/seller/${shop.sellerId}/posts`;
for (const lang of ['am', 'en']) {
  await shop.page.goto(at(lang));
  await shop.page.getByRole('heading', { name: WORDS[lang].posts.howTitle }).waitFor();
  await look(shop.page, 'how', lang);
}

// 2. Six posts at once, and one answer.
const photo = async (name, colour) => {
  const file = `${name}-${RUN}`;
  writeFileSync(join(FILES, file), await picture(shop.page, colour));
  return file;
};
const [front, back, shoe, tablet, late] = [await photo('front', '#1b1b1b'), await photo('back', '#3b4a6b'), await photo('shoe', '#8a5a3c'), await photo('tablet', '#c8102e'), await photo('late', '#0f6b4f')];
const PHONE_TITLE = `Samsung Galaxy A15 ${RUN}`;
await passOn(TELEGRAM, 11, { photo: front, album: 1, words: `${PHONE_TITLE}\n128GB, አዲስ\nዋጋ፦ 12,500 ብር\n☎️ 0911 00 23 45\n@selam_mobile_demo` });
await passOn(TELEGRAM, 12, { photo: back, album: 1 });
await passOn(TELEGRAM, 13, { photo: shoe, words: `የወንዶች ጫማ ${RUN}\nቁጥር 40, 41, 42\nዋጋ 2,800 ብር\nአዲስ` });
await passOn(TELEGRAM, 14, { photo: tablet, words: `Tecno Spark 20 ${RUN}\nbrand new\nየነበረው ዋጋ 16,000 ብር\nአሁን 14,500 ብር` });
await passOn(TELEGRAM, 15, { words: `Nokia 105 ${RUN}\nprice 2,100 birr\nnew` });
await passOn(TELEGRAM, 16, { words: 'መልካም በዓል ለሁላችሁም! 🎉' });
await passOn(TELEGRAM, 11, { photo: front, album: 2, words: 'the same post once more' });
await shop.page.waitForTimeout(9_000);
await work();
const told = (await shop.call('GET', '/api/v1/me/notifications')).body.find((one) => one.template === 'seller.posts_brought');
expect(told && told.params.drafts === 4 && told.params.no_goods === 1 && told.params.need === 2, `the answer: ${JSON.stringify(told?.params)}`);
console.log('2 six posts at once, and one answer');

// 3. All drafts on one page.
const card = (title) => shop.page.locator('[data-draft]', { hasText: title });
for (const lang of ['am', 'en']) {
  await shop.page.goto(at(lang));
  await card(PHONE_TITLE).waitFor();
  await look(shop.page, 'drafts', lang);
  await look(shop.page, 'one', lang, card(PHONE_TITLE));
}
expect(!(await card(PHONE_TITLE).innerText()).includes('0911 00 23 45') || await card(PHONE_TITLE).locator('details').count() > 0, 'the number of the shop stands in the draft');
await shop.page.getByLabel(p.pieces, { exact: false }).first().fill('3');
await shop.page.getByLabel(p.condition).first().selectOption('new');
await shop.page.locator('input[name=own]').check();
await shop.page.getByRole('button', { name: p.save, exact: true }).tap();
const all = shop.page.getByRole('button', { name: fill(p.putUpAll, { n: 2 }) });
await all.waitFor();
await all.tap();
await shop.page.getByText(fill(p.goingUp, { n: 2 })).waitFor();
await work();
await shop.page.getByText(fill(p.wentUp, { n: 2 })).waitFor({ timeout: 20_000 });
const listings = (await shop.call('GET', `/api/v1/seller/${shop.sellerId}/listings?lang=en`)).body;
const phone = listings.find((one) => one.title === PHONE_TITLE);
expect(phone?.price_santim === 1_250_000 && phone.available === 3, `the phone: ${JSON.stringify(phone)}`);
const shoes = listings.find((one) => one.title.includes(`ጫማ ${RUN}`));
const sizes = (await shop.call('GET', `/api/v1/seller/${shop.sellerId}/listings/${shoes.product_id}?lang=en`)).body;
expect(sizes.choices.map((one) => `${one.label} ${one.on_hand}`).join() === 'Size 40 3,Size 41 3,Size 42 3', `the shoes: ${JSON.stringify(sizes.choices)}`);
console.log('3 one press, and what was complete is on sale');

// 4. Two prices stood in it: the right one is pressed.
const tecno = card(`Tecno Spark 20 ${RUN}`);
expect((await tecno.innerText()).includes(fill(p.needs, { what: p.m_prices })), 'two prices, and the shop is not asked');
for (const lang of ['am', 'en']) {
  await shop.page.goto(at(lang));
  await tecno.getByRole('button', { name: WORDS[lang].posts.change }).tap();
  await look(shop.page, 'change', lang, tecno);
}
await tecno.getByRole('button', { name: /14,500/ }).tap();
await tecno.getByRole('button', { name: p.save, exact: true }).tap();
await tecno.getByRole('button', { name: p.putUp }).tap();
await tecno.getByText(p.goesUp).waitFor();
await work();
await tecno.waitFor({ state: 'detached', timeout: 20_000 });
console.log('4 the right price of two with one press');

// 5. The text of a post, pasted.
for (const lang of ['am', 'en']) {
  const page = shop.page;
  await page.goto(`${BASE}/${lang}/seller/${shop.sellerId}/listings/new`);
  const paste = page.locator('[data-paste]');
  await paste.locator('summary').tap();
  await paste.locator('textarea').fill(`የሴቶች ቦርሳ ${RUN}\nጥቁር ቆዳ\nዋጋ 3,200 ብር\nይደውሉ 0911 00 23 45`);
  await paste.getByRole('button', { name: WORDS[lang].posts.pasteRead }).tap();
  await paste.getByText(WORDS[lang].posts.pasteDone).waitFor();
  expect(await page.locator('input[name=price]').inputValue() === '3200', `the price: ${await page.locator('input[name=price]').inputValue()}`);
  expect((await page.locator('[name=title_am]').inputValue()).includes('ቦርሳ'), 'the title');
  await look(page, 'paste', lang, paste);
}
await main(shop.page).getByRole('button', { name: WORDS.en.listings.draftDrop }).tap().catch(() => undefined);
console.log('5 a pasted post fills in the form');

// 6. Another shop with a post of the same channel.
const other = await signedIn('another shop', 'piassa-electronics');
const OTHER_TELEGRAM = connect(other.me.id, 7_210_000_001 + RUN);
await passOn(OTHER_TELEGRAM, 21, { photo: late, words: `Infinix Hot 40 ${RUN}\nprice 13,900 birr\nnew` });
await shop.page.waitForTimeout(9_000);
await work();
for (const lang of ['am', 'en']) {
  await other.page.goto(`${BASE}/${lang}/seller/${other.sellerId}/posts`);
  await other.page.locator('[data-draft]').first().waitFor();
  await look(other.page, 'held', lang);
}
const staff = await open('staff');
await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
for (const lang of ['am', 'en']) {
  await staff.goto(`${BASE}/${lang}/admin/channels`);
  await staff.getByText('ሰላም ስልክ').first().waitFor();
  await look(staff, 'staff', lang);
}
console.log('6 two shops with one channel: staff look at both');

// 7. Many drafts: one further down stays open, with what is typed in it, while the page asks for all anew.
for (let n = 0; n < 34; n += 1) await passOn(TELEGRAM, 100 + n, { words: `Nokia ${RUN}-${n}\nprice 2,${100 + n} birr\nnew` });
await shop.page.waitForTimeout(9_000);
await work();
await shop.page.goto(at('en'));
const drafts = shop.page.locator('[data-draft]');
await drafts.nth(29).waitFor();
await shop.page.getByRole('button', { name: p.more, exact: true }).tap();
await drafts.nth(33).waitFor();
const [far, near] = [drafts.nth(32), drafts.nth(1)];
const farId = await far.getAttribute('data-draft');
await far.getByRole('button', { name: p.change }).tap();
await far.locator('input[name=title]').fill('Typed and not saved yet');
await near.getByRole('button', { name: p.change }).tap();
await near.locator('input[name=title]').fill('');
await near.getByRole('button', { name: p.save, exact: true }).tap();
await atField(near.locator('input[name=title]'), WORDS.en.atField.missing);
await near.locator('input[name=title]').fill(`Nokia of the journey ${RUN}`);
await near.locator('select[name=category_id]').selectOption({ label: '— Phones' });
await near.getByRole('button', { name: p.save, exact: true }).tap();
await shop.page.getByRole('heading', { name: `Nokia of the journey ${RUN}` }).waitFor();
await shop.page.waitForLoadState('networkidle');
expect(await drafts.count() >= 34, `after a save only ${await drafts.count()} drafts stand there`);
expect(await shop.page.locator(`[data-draft="${farId}"] input[name=title]`).inputValue() === 'Typed and not saved yet', 'what was typed further down is gone');
console.log('7 what is typed in a draft far down stays while the page asks anew');

nothingElseWentWrong([]);
await browser.close();
console.log('posts ok');
