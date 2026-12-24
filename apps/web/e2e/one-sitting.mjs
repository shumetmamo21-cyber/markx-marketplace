// A new shop puts up its products in one sitting (D-147): in Amharic only, on a 360-pixel
// phone, against a running API (8000) and web app (3000) filled by scripts/seed_demo.py
// (DEMO data):
//
//   node e2e/one-sitting.mjs [screenshot-folder]
//
// 1. The Seller centre of a shop that was just approved begins with "Your first steps".
// 2. The form asks in Amharic; English is folded away and never needed. The photos show at
//    once, any of them is made the first by the keyboard, and one is taken out.
// 3. The phone throws the page away: the words and numbers stand there again, the page says
//    that the photos must be chosen again, and the yes to the list of things never sold is
//    asked anew.
// 4. The first product is published, the second is made from it, the third from the second.
//    The third's answer is lost with the page: it is found again, not sent twice.
// 5. Buyers read them in both languages under a short address, find them by their Amharic
//    name, and see the photo that was made the first.
// 6. The steps are ticked by themselves, and the box goes with the last one.
// 7. A private link is never kept, and nothing is after signing out.
//
// Each run leaves one new demo shop with three products.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, fits, main, nothingElseWentWrong, PHONE, same, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const [shots] = process.argv.slice(2);
const words = Object.fromEntries(['am', 'en'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const am = words.am;
const l = am.listings;
const digits = (count) => Array.from({ length: count }, () => randomInt(10)).join('');
const RUN = digits(4);
const NAMES = [`ጥቁር የቆዳ ቦርሳ ${RUN}`, `ቡናማ የቆዳ ቦርሳ ${RUN}`, `ቀይ የቆዳ ቦርሳ ${RUN}`];
const WORDS = 'በእጅ የተሰፋ እውነተኛ ቆዳ፣ ሁለት ኪስ ያለው።';
const shot = (page, name) => (shots ? page.screenshot({ path: `${shots}/one-sitting-${name}.png`, fullPage: true }) : null);
const say = (text, values) => Object.entries(values).reduce((all, [key, value]) => all.replaceAll(`{${key}}`, String(value)), text);
const python = (args, script) => {
  const done = spawnSync('uv', ['run', 'python', ...args, ...(script ? ['-c', script] : [])], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the preparation: ${`${done.stdout}${done.stderr}`.slice(-800)}`);
};

const browser = await chromium.launch();
try {
  // What a phone's camera gives: larger than MarkX keeps, each of another colour.
  const studio = await (await browser.newContext({ viewport: { width: 1000, height: 750 } })).newPage();
  const photo = async (name, colour) => {
    await studio.setContent(`<body style="margin:0;background:#e9e4da;display:grid;place-items:center;height:100vh"><svg width="620" height="560" viewBox="0 0 62 56"><path d="M20 18v-6a11 11 0 0122 0v6" fill="none" stroke="${colour}" stroke-width="3"/><rect x="5" y="17" width="52" height="36" rx="5" fill="${colour}"/><rect x="5" y="17" width="52" height="13" rx="5" fill="#0003"/><rect x="28" y="27" width="6" height="7" rx="1.5" fill="#d9b45b"/></svg></body>`);
    return { name: `${name}.jpg`, mimeType: 'image/jpeg', buffer: await studio.screenshot({ type: 'jpeg', quality: 90 }) };
  };
  const [black, grey, blue, brown, red] = [await photo('black', '#1c1c1c'), await photo('grey', '#777777'), await photo('blue', '#1f4fb0'), await photo('brown', '#7a4a22'), await photo('red', '#b3231d')];

  // A new shop, that staff have just approved.
  const shop = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  watch(shop, 'the shop');
  const phone = `0915${digits(6)}`;
  await shop.goto(`${BASE}/am/sign-in?next=/am/seller`);
  const call = caller(shop);
  expect((await call('POST', '/api/v1/auth/otp/request', { phone, language: 'am' })).status < 300, 'a code');
  const code = (await call('GET', `/api/v1/dev/sms-inbox?phone=${phone}`)).body.at(-1).text.match(/\b\d{6}\b/)[0];
  expect((await call('POST', '/api/v1/auth/otp/verify', { phone, code })).status === 200, 'signing in');
  const applied = await call('POST', '/api/v1/seller/applications', {
    kind: 'business', legal_name: 'ሰላም ቆዳ ኃ.የተ.የግ.ማ (DEMO)', trade_name: `ሰላም ቆዳ ${RUN}`, tin: `9${digits(9)}`, licence_number: 'AA/14/2/000123/2018',
    contact_phone: phone, shop_address: 'መርካቶ፣ ቆዳ ተራ፣ ሱቅ 12',
  });
  expect(applied.status === 201, `an application: ${applied.status} ${JSON.stringify(applied.body)}`);
  const id = applied.body.id;
  python(['-c', `import sys, uuid
from datetime import UTC, datetime
from markx.core.db import session_scope
from markx.payments import models
from markx.sellers.models import Seller
with session_scope() as db:
    shop = db.get(Seller, uuid.UUID(sys.argv[1]))
    shop.review_state, shop.status, shop.verification_level, shop.reviewed_at, shop.verified_at = "approved", "active", 2, datetime.now(UTC), datetime.now(UTC)`, id]);
  const base = `${BASE}/am/seller/${id}`;
  const kept = () => shop.evaluate(() => localStorage.getItem('markx_draft'));
  const listings = async () => (await call('GET', `/api/v1/seller/${id}/listings?lang=am`)).body;

  // 1. Its first page.
  const f = am.firstSteps;
  const box = shop.getByRole('region', { name: f.title });
  const steps = async () => box.getByRole('listitem').evaluateAll((items) => items.map((item) => item.textContent.replace(/\s+/g, ' ')));
  await shop.goto(base, { waitUntil: 'networkidle' });
  const first = await steps();
  expect(first.length >= 3 && first.every((step) => step.includes(f.isOpen)), `the first steps: ${JSON.stringify(first)}`);
  await accessible(shop, 'the first steps (am)');
  await shot(shop, 'first-steps-am');
  console.log(`1 a shop that was just approved sees ${first.length} first steps, none done`);

  // 2. The form in Amharic, and the photos.
  await box.getByRole('link', { name: f.product }).tap();
  await shop.waitForURL(`${base}/listings/new`);
  await shop.getByRole('heading', { name: l.new, level: 1 }).waitFor();
  const title = shop.locator('input[name=title_am]');
  await title.waitFor();
  expect(await shop.locator('input[name=title_en]').isVisible() === false, 'the English words are not folded away');
  expect(await title.getAttribute('required') !== null && await shop.locator('input[name=title_en]').getAttribute('required') === null, 'which title is needed');
  await accessible(shop, 'a new product, empty (am)');
  const photos = shop.locator('ol', { has: shop.locator('img[src^="blob:"]') }).getByRole('listitem');
  const chosen = (n) => shop.waitForFunction((count) => document.querySelectorAll('ol img[src^="blob:"]').length === count, n);
  await shop.setInputFiles('input[name=photos]', [black, grey]);
  await chosen(2);
  await shop.setInputFiles('input[name=photos]', blue); // one more from the camera is added
  await chosen(3);
  await shop.getByText(say(l.photosChosen, { count: 3, max: (await call('GET', '/api/v1/help')).body.photos_at_most })).waitFor();
  const sources = () => photos.locator('img').evaluateAll((all) => all.map((one) => one.src));
  const [one, two, three] = await sources();
  // By the keyboard: the third becomes the first; what it did is read out where the keyboard is.
  const makeFirst = photos.nth(2).getByRole('button', { name: l.photoMakeFirst });
  await makeFirst.focus();
  await shop.keyboard.press('Enter');
  expect(same(await sources(), [three, one, two]), 'the third photo is not the first');
  expect(await shop.evaluate(() => document.activeElement?.getAttribute('role') === 'status' && document.activeElement.textContent) === l.photoFirstDone, 'what the button did is not said');
  await photos.nth(2).getByRole('button', { name: l.photoOut }).tap();
  expect(same(await sources(), [three, one]), 'the photo was not taken out');
  await accessible(shop, 'a new product with its photos (am)');
  console.log('2 the form asks in Amharic; three photos show at once, the last is made the first with the keyboard, one is taken out');

  // 3. What was typed is there again after the phone has thrown the page away.
  const fill = async (name, price, quantity) => {
    if (name) await title.fill(name);
    if (price) await shop.locator('input[name=price]').fill(price);
    if (quantity) await shop.locator('input[name=quantity]').fill(quantity);
  };
  await fill(NAMES[0], '2450', '3');
  await shop.locator('textarea[name=description_am]').fill(WORDS);
  await shop.locator('select[name=category_id]').selectOption({ index: 3 });
  await shop.locator('select[name=condition]').selectOption('new');
  await shop.locator('input[name=handmade]').check();
  await shop.locator('input[name=rider]').check();
  await shop.locator('input[name=warranty_months]').fill('6');
  await shop.locator('input[name=banned]').check();
  const category = await shop.locator('select[name=category_id]').inputValue();
  await shot(shop, 'form-am');
  await shop.reload({ waitUntil: 'networkidle' });
  await shop.getByText(l.draftBack).waitFor();
  await shop.waitForFunction((words) => { const at = [...document.querySelectorAll('main p')].find((line) => line.textContent === words)?.getBoundingClientRect(); return at && at.top >= 0 && at.bottom <= window.innerHeight; }, l.draftBack);
  const inForm = () => shop.evaluate(() => Object.fromEntries([...document.querySelectorAll('main form [name]')].filter((field) => field.type !== 'radio' || field.checked).map((field) => [field.name, field.type === 'checkbox' ? field.checked : field.value])));
  const COPIED = { title_am: NAMES[0], description_am: WORDS, category_id: category, condition: 'new', handmade: true, price: '2450', sold: 'stock', collection: true, rider: true, courier: false, warranty_months: '6', title_en: '', description_en: '' };
  const has = (form, wanted, label) => Object.entries(wanted).forEach(([name, value]) => expect(form[name] === value, `${label}: ${name} is ${JSON.stringify(form[name])}, not ${JSON.stringify(value)}`));
  has(await inForm(), { ...COPIED, price: '2450', quantity: '3', banned: false, photos: '' }, 'after the page came back');
  expect(await photos.count() === 0, 'photos that are not there');
  await accessible(shop, 'what was typed is there again (am)');
  await shot(shop, 'draft-am');
  console.log('3 the page went away: words and numbers stand there again, the photos and the yes to the list are asked for anew');

  // 4. Published; then the next from it, and the next from that.
  const publish = async () => {
    await shop.locator('input[name=banned]').check();
    await shop.getByRole('button', { name: l.publish }).tap();
  };
  const isLive = async () => {
    await shop.waitForURL(/\/listings\/[0-9a-f-]{36}\?created=/, { timeout: 30_000 });
    await shop.getByRole('link', { name: l.another }).waitFor();
    return shop.url().match(/listings\/([0-9a-f-]{36})/)[1];
  };
  await shop.setInputFiles('input[name=photos]', [grey, black]);
  await chosen(2);
  await photos.nth(1).getByRole('button', { name: l.photoMakeFirst }).tap();
  await publish();
  const made = [await isLive()];
  await shop.getByText(l.published).waitFor();
  expect(await kept() === null, 'what was typed is still kept after publishing');
  await shop.getByRole('link', { name: l.addNext }).waitFor();
  await accessible(shop, 'published, and what next (am)');
  await shot(shop, 'published-am');

  await shop.getByRole('link', { name: l.another }).tap();
  await shop.waitForURL(`${base}/listings/new?like=${made[0]}`);
  await shop.getByText(say(l.likeLead, { title: NAMES[0] })).waitFor();
  has(await inForm(), { ...COPIED, quantity: '', banned: false, photos: '' }, 'another like the first');
  await accessible(shop, 'another like this one (am)');
  await shot(shop, 'another-am');
  await fill(NAMES[1], null, '2');
  await shop.setInputFiles('input[name=photos]', brown);
  await chosen(1);
  await publish();
  made.push(await isLive());

  // From "My listings", and the page goes before MarkX's answer comes.
  await shop.goto(`${base}/listings`, { waitUntil: 'networkidle' });
  await accessible(shop, 'my listings (am)');
  await fits(shop, 'my listings (am)');
  await shot(shop, 'listings-am');
  await shop.getByRole('link', { name: l.another }).filter({ hasText: NAMES[1] }).tap();
  await shop.waitForURL(`${base}/listings/new?like=${made[1]}`);
  await fill(NAMES[2], '2600', '1');
  await shop.setInputFiles('input[name=photos]', red);
  await chosen(1);
  let arrived;
  const answered = new Promise((done) => { arrived = done; });
  await shop.route(`**/api/v1/seller/${id}/listings?lang=am`, async (route) => {
    await route.fetch(); // it reaches MarkX; the answer never reaches the phone
    arrived();
  });
  await publish();
  await answered;
  await shop.goto(`${base}/listings/new?like=${made[1]}`);
  // Only now: a request that is still held would go out a second time.
  await shop.unroute(`**/api/v1/seller/${id}/listings?lang=am`);
  made.push(await isLive());
  await shop.getByText(l.arrivedBefore).waitFor();
  const mine = await listings();
  expect(same(mine.map((row) => row.title), NAMES.toReversed()), `the shop's products: ${JSON.stringify(mine.map((row) => row.title))}`);
  expect(await kept() === null, 'what was typed is still kept after it had arrived');
  console.log('4 three products, the second and the third made from the one before; one whose answer was lost was found, not sent twice');

  // 5. What buyers see.
  python(['-m', 'markx.worker', '--once']);
  const buyer = await (await browser.newContext(PHONE)).newPage();
  watch(buyer, 'a buyer');
  for (const lang of ['am', 'en']) {
    await buyer.goto(`${BASE}/${lang}/search?q=${encodeURIComponent(NAMES[0])}`, { waitUntil: 'networkidle' });
    await main(buyer).getByRole('link', { name: NAMES[0] }).first().tap();
    await buyer.waitForURL(/\/p\/p-[a-z0-9]{7}/);
    const heading = buyer.getByRole('heading', { name: NAMES[0], level: 1 });
    await heading.waitFor();
    expect(await heading.getAttribute('lang') === (lang === 'en' ? 'am' : null), `the name's language on the ${lang} page`);
    expect(await buyer.getByText(WORDS).first().getAttribute('lang') === (lang === 'en' ? 'am' : null), `the words' language on the ${lang} page`);
    await accessible(buyer, `a product in Amharic only (${lang})`);
    await shot(buyer, `product-${lang}`);
  }
  const shown = mine.find((row) => row.title === NAMES[0]);
  const after = (await listings()).find((row) => row.title === NAMES[0]);
  expect(shown.slug === after.slug && after.shown_to_buyers, 'the first product is not shown');
  const middle = await buyer.evaluate(async (url) => {
    const picture = new Image();
    picture.crossOrigin = 'anonymous';
    picture.src = url;
    await picture.decode();
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1;
    const c = canvas.getContext('2d');
    c.drawImage(picture, picture.naturalWidth * 0.3, picture.naturalHeight * 0.72, 4, 4, 0, 0, 1, 1);
    return c.getImageData(0, 0, 1, 1).data[0];
  }, new URL(after.thumb_url, BASE).href);
  expect(middle < 70, `the photo in lists is not the one that was made the first (${middle})`);
  console.log('5 buyers find it by its Amharic name on both sites; its address is short, and the page says which language the words are in');

  // 6. The other steps, ticked by what is done.
  const s = am.seller;
  await shop.goto(base, { waitUntil: 'networkidle' });
  expect((await steps())[0].includes(f.isDone), 'the first product is not ticked');
  await box.getByRole('link', { name: f.shop }).tap();
  await shop.waitForURL(`${base}/store`);
  await shop.getByRole('button', { name: s.logoUpload }).waitFor();
  await shop.setInputFiles('input[type=file]', brown);
  await shop.getByRole('button', { name: s.logoUpload }).tap();
  await until(async () => (await call('GET', `/api/v1/seller/${id}/store`)).body.logo_url !== null, 'the shop\'s picture');
  await shop.locator('input[name=working_hours]').fill('ሰኞ–ቅዳሜ፣ ከ2:30 እስከ 12:00');
  await shop.locator('form', { has: shop.locator('input[name=working_hours]') }).locator('button[type=submit]').tap();
  await until(async () => (await call('GET', `/api/v1/seller/${id}/store`)).body.working_hours !== '', 'the working hours');
  await shop.goto(base, { waitUntil: 'networkidle' });
  expect((await steps())[1].includes(f.isDone), 'the shop\'s picture and hours are not ticked');
  await shot(shop, 'first-steps-half-am');
  await box.getByRole('link', { name: f.sign }).tap();
  await shop.waitForURL(`${base}/store#share-store`);
  await shop.getByRole('link', { name: am.share.qrDownload }).tap();
  const left = async () => (await call('GET', `/api/v1/seller/${id}/first-steps`)).body.filter((step) => !step.done).map((step) => step.key);
  await until(async () => !(await left()).includes('sign'), 'the sign is not ticked');
  await shop.goto(base, { waitUntil: 'networkidle' });
  if ((await left()).length) {
    // Where this server has Telegram, that step is left: the shop closes the box.
    await box.getByRole('button', { name: f.close }).tap();
  }
  await box.waitFor({ state: 'detached' });
  await shop.reload({ waitUntil: 'networkidle' });
  expect(await box.count() === 0, 'the box came back');
  expect(s.quickTitle && await shop.getByRole('heading', { name: s.quickTitle }).count() === 1, 'the Seller centre itself');
  console.log('6 each step is ticked by what is done; then the box goes and stays away');

  // 7. What is never kept.
  await shop.goto(`${base}/listings/new`, { waitUntil: 'networkidle' });
  await shop.locator('input[name=selling][value=digital]').check();
  await title.fill('የሙከራ ፋይል');
  await shop.locator('input[name=digital_kind][value=link]').check();
  await shop.locator('input[name=digital_link]').fill('https://private.example/secret');
  await shop.locator('input[name=price]').fill('99');
  expect((await kept()).includes('የሙከራ ፋይል') && (await kept()).includes('"link"') && !(await kept()).includes('private.example'), `what is kept: ${await kept()}`);
  await shop.goto(`${BASE}/am/account`, { waitUntil: 'networkidle' });
  await main(shop).getByRole('button', { name: am.auth.signOut, exact: true }).first().tap();
  await shop.waitForURL((url) => !url.pathname.includes('/account'));
  expect(await kept() === null, 'something is kept after signing out');
  console.log('7 the private link is never kept, and nothing is after signing out');
  nothingElseWentWrong([]);
} finally {
  await browser.close();
}

async function until(ready, what) {
  for (let i = 0; i < 40; i += 1) {
    if (await ready()) return;
    await new Promise((done) => setTimeout(done, 250));
  }
  throw new Error(what);
}
