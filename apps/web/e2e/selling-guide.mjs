// The guide "Selling on MarkX, step by step" and the Help page (D-142), against a
// running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   node e2e/selling-guide.mjs [screenshot-folder]
//   node e2e/selling-guide.mjs draw [step]   draws the guide's pictures anew, or those of one step
//
// 1. Each step has its sentences and its picture, in both languages; a picture is
//    fetched only when it comes near. No sentence has a number that no rule gave it.
// 2. The guide prints on a few pages of A4, with every picture.
// 3. Help answers every question, and leads to the guide; so do "Become a seller" and
//    the Seller centre.
//
// `draw` makes what the pictures show (a listing, orders, a digital listing's place to
// pay) in a demo shop, and photographs the real pages. Run it when one of them changes.
import { spawnSync } from 'node:child_process';
import { createHash, randomInt } from 'node:crypto';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

import { accessible, BASE, caller, expect, inBothLanguages, main, nothingElseWentWrong, PHONE, SHOPS, signIn, watch } from './phone.mjs';
import { BRAND, BRAND_AM, messages, TELEGRAM_IS_ON } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const [asked, only] = process.argv.slice(2);
const draws = asked === 'draw';
const shots = draws ? undefined : asked;
const STEPS = ['open', 'send', 'product', 'price', 'answer', 'questions', 'pack', 'code', 'pay', 'confirm', 'digital', 'fee', 'never'];
const LANGS = ['en', 'am'];
const words = Object.fromEntries(LANGS.map((lang) => [lang, messages(lang)]));
const run = `${randomInt(1e5, 1e6)}`;
const FOLDER = fileURLToPath(new URL('../public/guide/', import.meta.url));

const browser = await chromium.launch();
try {
  const signedIn = async (who, phone, size = PHONE) => {
    const page = await (await browser.newContext({ ...size, ...(shots || draws ? { deviceScaleFactor: 2 } : {}) })).newPage();
    watch(page, who);
    await page.goto(`${BASE}/en/sign-in?next=/en/cart`);
    await signIn(page, phone);
    await page.waitForURL(`${BASE}/en/cart`);
    return page;
  };
  const done = async (answer, what) => {
    const { status, body } = await answer;
    expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
    return body;
  };
  const refused = [];
  const api = (args, script) => {
    const made = spawnSync('uv', ['run', 'python', '-c', script, ...args], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
    expect(made.status === 0, `the preparation: ${made.stderr.slice(-800)}`);
  };

  if (draws) {
    // A phone's screen; what the bottom bar covers is cut off.
    const SCREEN = { ...PHONE, viewport: { width: 360, height: 640 } };
    const shop = await signedIn('the shop', SHOPS['bole-phone-house'], SCREEN);
    const asShop = caller(shop);
    const id = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === 'bole-phone-house').seller_id;
    const offers = (await done(asShop('GET', `/api/v1/seller/${id}/offers`), 'the offers')).filter((one) => one.status === 'active' && one.delivers_by_seller_rider !== false);
    const buyer = await signedIn('the buyer', `0916${String(randomInt(0, 1e6)).padStart(6, '0')}`, SCREEN);
    const asBuyer = caller(buyer);
    const zones = await done(asBuyer('GET', '/api/v1/delivery/zones'), 'the areas');
    const area = zones.flatMap((zone) => zone.areas ?? [])[0];
    /** One order each, in the state its picture shows. */
    const orderAt = async (steps) => {
      const customer = await signedIn('a buyer', `0917${String(randomInt(0, 1e6)).padStart(6, '0')}`, SCREEN);
      const call = caller(customer);
      const address = await done(call('POST', '/api/v1/me/addresses', { recipient_name: 'Demo Buyer', phone: '0911000950', delivery_area_id: area.id, landmark: 'Demo building, second floor' }), 'the address');
      let order;
      for (const offer of offers) {
        await call('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 });
        const deliveries = [{ store_slug: 'bole-phone-house', method: 'seller_rider' }];
        const quote = await call('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries });
        if (quote.status === 200) {
          order = await call('POST', '/api/v1/checkout', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.body.grand_total_santim, idempotency_key: `guide-${run}-${randomInt(1e6)}` });
          if (order.status < 300) break;
          refused.push(['a buyer', order.status]);
        } else refused.push(['a buyer', quote.status]); // not every product can be brought there
        await call('DELETE', `/api/v1/cart/items/${offer.id}`);
      }
      expect(order?.status < 300, `no order could be placed: ${JSON.stringify(order?.body)}`);
      const part = (await done(asShop('GET', `/api/v1/seller/${id}/orders`), 'the orders')).find((one) => one.order_code === order.body.code).id;
      for (const step of steps) {
        const body = step === 'handover' ? { code: (await done(call('GET', `/api/v1/me/orders/${order.body.id}`), 'the order')).seller_orders[0].handover_code } : {};
        await done(asShop('POST', `/api/v1/seller/${id}/orders/${part}/${step}`, body), step);
      }
      await customer.context().close();
      return part;
    };
    // A buyer asks before ordering (D-172).
    const asks = await done(asBuyer('GET', `/api/v1/catalog/stores/bole-phone-house/offers?lang=en`), 'what the shop sells');
    await done(asBuyer('POST', `/api/v1/catalog/products/${asks[0].product_slug}/questions`, { store_slug: 'bole-phone-house', question: 'የዚህ ሳጥን ገና ተዘግቷል? Is its box still closed?', idempotency_key: `guide-${run}` }), 'the question');
    const waiting = await orderAt([]);
    const accepted = await orderAt(['confirm']);
    const onTheWay = await orderAt(['confirm', 'ready', 'dispatch']);
    const delivered = await orderAt(['confirm', 'ready', 'dispatch', 'handover']);
    const person = await signedIn('somebody new', `0918${String(randomInt(0, 1e6)).padStart(6, '0')}`, SCREEN);
    const base = `/seller/${id}`;
    const button = (page, name) => main(page).getByRole('button', { name, exact: true }).first();
    const places = {
      open: [person, '/seller', (page) => main(page).locator('form').first()],
      send: [shop, `${base}/delivery`, (page) => main(page).getByRole('heading', { level: 1 }), 80],
      product: [shop, `${base}/listings/new`, (page) => main(page).locator('form fieldset').nth(1), 70],
      price: [shop, `${base}/offers`, (page) => main(page).locator('input').first(), 210],
      answer: [shop, `${base}/orders/${waiting}`, (page, t) => button(page, t.seller.confirm), 420],
      questions: [shop, `${base}/questions`, (page) => main(page).locator('[data-question]').first(), 90],
      pack: [shop, `${base}/orders/${accepted}`, (page, t) => button(page, t.seller.markReady), 330],
      code: [shop, `${base}/orders/${onTheWay}`, (page, t) => button(page, t.seller.handover), 330],
      pay: [shop, `${base}/orders/${delivered}`, (page, t) => button(page, t.seller.recordPayment), 330],
      confirm: [shop, base, (page) => main(page).locator('[data-prices] section'), 130],
      digital: [shop, `${base}/buyers-pay`, (page) => main(page).getByRole('heading', { level: 1 })],
      fee: [shop, `${base}/bills`, (page) => main(page).getByRole('heading', { level: 1 })],
      never: [shop, '/banned-items', (page) => main(page).getByRole('heading', { level: 1 }), 135],
    };
    api([id], `import sys, uuid
from datetime import UTC, datetime, timedelta
from sqlalchemy import update
from markx.core.db import session_scope
from markx.offers.models import Offer
with session_scope() as db:
    db.execute(update(Offer).where(Offer.seller_id == uuid.UUID(sys.argv[1]), Offer.status == 'active').values(price_confirmed_at=datetime.now(UTC) - timedelta(days=12)))`);
    // Two photos of a cup, as a phone takes them.
    const studio = await (await browser.newContext({ viewport: { width: 800, height: 800 } })).newPage();
    const cups = [];
    for (const colour of ['#1b6b4f', '#b4552d']) {
      await studio.setContent(`<body style="margin:0;background:#ece7dd;display:grid;place-items:center;height:100vh"><svg width="560" height="560" viewBox="0 0 56 56"><ellipse cx="26" cy="47" rx="20" ry="4" fill="#0002"/><path d="M40 22h5a6 6 0 010 13h-6" fill="none" stroke="${colour}" stroke-width="4"/><path d="M9 15h34l-4 27a5 5 0 01-5 4H18a5 5 0 01-5-4z" fill="${colour}"/><ellipse cx="26" cy="15" rx="17" ry="4" fill="#4a2c17"/></svg></body>`);
      cups.push({ name: 'cup.jpg', mimeType: 'image/jpeg', buffer: await studio.screenshot({ type: 'jpeg', quality: 90 }) });
    }
    // The shop asks its own prices, and staff have set none of MarkX's, as on a site that begins (D-182).
    const markxPrices = (now) => api([now], `import sys
from sqlalchemy import update
from markx.core.db import session_scope
from markx.delivery.models import DeliveryRate
with session_scope() as db:
    db.execute(update(DeliveryRate).values(is_active=sys.argv[1] == 'on'))`);
    markxPrices('off');
    await done(asShop('PUT', `/api/v1/seller/${id}/delivery`, { own_town: 'shop', own: { carrier: 'seller_rider', fee_santim: 12_000, days: 1 }, other_towns: 'all', carrier: 'seller_rider', others: { carrier: 'seller_rider', fee_santim: 35_000, days: 3 }, prices: [] }), 'where it sends');
    for (const [step, [page, path, part, down = 100]] of Object.entries(places)) {
      if (only && step !== only) continue;
      for (const lang of LANGS) {
        await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
        const seen = part(page, words[lang]);
        await seen.waitFor();
        if (step === 'code') await seen.click(); // the field for the code
        if (step === 'product') {
          await page.setInputFiles('input[name=photos]', cups);
          await page.waitForFunction(() => document.querySelectorAll('ol img[src^="blob:"]').length === 2);
        }
        await seen.evaluate((element, from) => window.scrollTo(0, element.getBoundingClientRect().top + window.scrollY - from), down);
        await page.waitForTimeout(250);
        const raw = `${FOLDER}${step}-${lang}.png`;
        await page.screenshot({ path: raw, clip: { x: 0, y: 0, width: 360, height: 560 } });
        api([raw], `import os, sys
from PIL import Image
Image.open(sys.argv[1]).convert('RGB').resize((540, 840), Image.Resampling.LANCZOS).save(sys.argv[1][:-3] + 'webp', quality=62, method=6)
os.unlink(sys.argv[1])`);
      }
      console.log(`drawn: ${step}`);
    }
    markxPrices('on');
    await done(asShop('POST', `/api/v1/seller/${id}/offers/check-in`, {}), 'confirming the prices again');
    // Under which name and which sign they were taken: the header stands in each (D-196).
    const place = new URL('../../../brand/', import.meta.url);
    if (!only) writeFileSync(new URL('guide-pictures.json', place), `${JSON.stringify({ taken_as: BRAND, in_amharic: BRAND_AM, sign: createHash('sha256').update(readFileSync(new URL('sign.svg', place))).digest('hex') }, null, 2)}\n`);
  }

  // 1. The steps, as somebody with a slow phone reads them.
  const guest = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  watch(guest, 'a visitor');
  const step = (page) => main(page).locator('[data-steps] > li');
  for (const lang of LANGS) {
    const fetched = new Set();
    guest.on('response', (answer) => { if (answer.url().includes('/guide/')) fetched.add(new URL(answer.url()).pathname); });
    await guest.goto(`${BASE}/${lang}/selling`, { waitUntil: 'networkidle' });
    expect(await step(guest).count() === STEPS.length, `${await step(guest).count()} steps`);
    expect(fetched.size < STEPS.length, `every picture came at once: ${[...fetched]}`);
    const text = await main(guest).innerText();
    expect(!/[{}]|undefined|null|NaN/.test(text), 'a number is missing in a sentence');
    for (const [n, id] of STEPS.entries()) {
      expect(existsSync(`${FOLDER}${id}-${lang}.webp`), `no picture for ${id} in ${lang}`);
      await step(guest).nth(n).scrollIntoViewIfNeeded();
      await guest.waitForFunction(({ id, lang }) => { const image = document.querySelector(`#${id} img`); return image.complete && image.naturalWidth === 540 && image.src.endsWith(`${id}-${lang}.webp`); }, { id, lang });
    }
    guest.removeAllListeners('response');
  }
  await inBothLanguages(guest, '/selling', (page) => main(page).getByRole('heading', { level: 1 }), 'the guide for shops', { shots, name: 'guide-top' });
  await inBothLanguages(guest, '/selling', (page) => main(page).locator('#answer'), 'one of its steps', { shots, name: 'guide-step' });
  console.log(`1 the guide has ${STEPS.length} steps, each with its sentences and its picture, in both languages`);

  // 2. On paper.
  for (const lang of LANGS) {
    const page = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
    await page.goto(`${BASE}/${lang}/selling`, { waitUntil: 'networkidle' });
    await page.evaluate(() => { window.print = () => { window.printed = [...document.querySelectorAll('[data-steps] img')].every((image) => image.complete && image.naturalWidth > 0); }; });
    await main(page).getByRole('button', { name: words[lang].guide.print, exact: true }).click();
    await page.waitForFunction(() => window.printed !== undefined);
    expect(await page.evaluate(() => window.printed), 'it printed before its pictures were there');
    const paper = await page.pdf({ format: 'A4', preferCSSPageSize: true, printBackground: true, ...(shots ? { path: `${shots}/guide-${lang}.pdf` } : {}) });
    const pages = paper.toString('latin1').match(/\/Type\s*\/Page\b(?!s)/g).length;
    expect(pages >= 2 && pages <= 6, `it prints on ${pages} pages`);
    await page.emulateMedia({ media: 'print' });
    expect(await page.locator('header:visible, footer:visible, nav:visible').count() === 0, 'the bars around the page are printed');
    console.log(`2 ${lang}: it prints on ${pages} pages of A4, with every picture`);
    await page.context().close();
  }

  // 3. Help, and the ways to the guide.
  const questions = ['order', 'guest', 'delivery', 'pay', 'code', 'no-answer', 'cancel', 'problem', 'received', 'digital', 'sign-in', ...(TELEGRAM_IS_ON ? ['telegram', 'lost-telegram'] : []), 'data', 'sell'];
  for (const lang of LANGS) {
    await guest.goto(`${BASE}/${lang}/help`, { waitUntil: 'networkidle' });
    for (const id of questions) expect(await main(guest).locator(`#help-${id}`).count() === 1, `Help does not answer: ${id} (${lang})`);
    expect(!/[{}]|undefined|null|NaN/.test(await main(guest).innerText()), 'a number is missing in an answer');
  }
  await inBothLanguages(guest, '/help', (page) => main(page).locator('#help-code'), 'Help', { shots, name: 'help-answers' });
  const toGuide = (page, lang = 'en') => main(page).locator(`a[href="/${lang}/selling"]`).first();
  await guest.goto(`${BASE}/en/sign-in?next=/en/seller`);
  await toGuide(guest).waitFor();
  const link = (page, lang) => toGuide(page, lang);
  await inBothLanguages(guest, '/sign-in?next=/en/seller', link, 'the way to the guide before an account', { shots, name: 'guide-from-sign-in' });
  const owner = await signedIn('a shop', SHOPS['merkato-mobile']);
  const shopId = (await caller(owner)('GET', '/api/v1/me')).body.sellers[0].seller_id;
  await owner.goto(`${BASE}/en/seller/${shopId}`, { waitUntil: 'networkidle' });
  await accessible(owner, 'the Seller centre');
  await toGuide(owner).click();
  await owner.waitForURL(`${BASE}/en/selling`);
  const anybody = await signedIn('somebody new', `0918${String(randomInt(0, 1e6)).padStart(6, '0')}`);
  await anybody.goto(`${BASE}/en/seller`);
  await toGuide(anybody).waitFor();
  await inBothLanguages(anybody, '/seller', link, 'the way to the guide on "Become a seller"', { shots, name: 'guide-from-application' });
  console.log('3 Help answers every question; it, "Become a seller" and the Seller centre lead to the guide');

  nothingElseWentWrong(refused);
  console.log('THE GUIDE FOR SHOPS AND HELP: ALL PASSED');
} finally {
  await browser.close();
}
