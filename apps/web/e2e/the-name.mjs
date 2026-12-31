// The name of the marketplace and its sign (D-196), in a real browser against a running API
// (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/the-name.mjs [screenshot-folder]
//
// 1. On the smallest phone, 320 pixels wide, the sign, the name and the buttons beside them stand in
//    one row of the dark green header, on the shop's side and in the seller centre, in English and in
//    Amharic; nothing is cut off, laid over something else or wider than the screen.
// 2. The header, the title, the icon's name on a phone and a printed rule say the name; so do the names
//    of the files that a shop and staff download.
//
// It takes the name from its one place, so it holds for any: the workflow "Another name" runs it with
// a short name, a long one and one of two words.
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, fits, main, nothingElseWentWrong, signIn, signInStaff, watch } from './phone.mjs';
import { BRAND, BRAND_AM, FILE, messages } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const SMALLEST = { viewport: { width: 320, height: 640 }, hasTouch: true, isMobile: true, deviceScaleFactor: shots ? 2 : 1 };
const words = { en: messages('en'), am: messages('am') };

/** What stands in the header's first row, and whether all of it is there. */
async function header(page, label) {
  await fits(page, label);
  const seen = await page.evaluate((name) => {
    const bar = document.querySelector('header');
    const sign = bar.querySelector('svg[viewBox="0 0 24 24"]:not(button svg)');
    const link = [...bar.querySelectorAll('a')].find((one) => one.textContent.replace(/\s+/g, ' ').includes(name));
    const box = (one) => { const { left, right, top, bottom } = one.getBoundingClientRect(); return { left, right, top, bottom }; };
    const letters = [...link.querySelectorAll('span')].filter((one) => !one.children.length && !one.classList.contains('sr-only'));
    const others = [...bar.querySelectorAll('a, button, summary')].filter((one) => one !== link && !one.classList.contains('sr-only') && one.getClientRects().length && !one.closest('form'));
    return {
      sign: Boolean(sign), link: box(link), letters: letters.map(box), size: parseFloat(getComputedStyle(letters[0]).fontSize),
      cut: letters.some((one) => one.scrollWidth > one.clientWidth + 1 && getComputedStyle(one).overflow !== 'visible'),
      others: others.map((one) => ({ ...box(one), says: one.textContent.trim().slice(0, 30) || one.getAttribute('aria-label') })),
    };
  }, BRAND);
  expect(seen.sign, `${label}: the sign is not there`);
  expect(!seen.cut && seen.letters.length === BRAND.split(' ').length, `${label}: the name is cut off`);
  expect(seen.size >= 12, `${label}: the letters of the name are ${seen.size} pixels`);
  const right = Math.max(...seen.letters.map((one) => one.right));
  const row = seen.others.filter((one) => one.top < seen.link.bottom - 8 && one.bottom > seen.link.top + 8);
  expect(row.length >= 1, `${label}: the buttons stand in another row: ${JSON.stringify(seen)}`);
  for (const one of seen.others) {
    const over = one.left < right - 0.5 && one.right > seen.letters[0].left + 0.5 && one.top < seen.letters.at(-1).bottom && one.bottom > seen.letters[0].top;
    expect(!over, `${label}: "${one.says}" lies over the name`);
  }
  return row.length;
}

const browser = await chromium.launch();
try {
  const open = async (who) => {
    const page = await (await browser.newContext(SMALLEST)).newPage();
    watch(page, who);
    return page;
  };
  const visitor = await open('a visitor');
  for (const [lang, name] of [['en', BRAND], ['am', BRAND_AM]]) {
    await visitor.goto(`${BASE}/${lang}`);
    expect(await header(visitor, `/${lang}`) >= 3, `/${lang}: the language, the account and the cart do not stand beside the name`);
    expect((await visitor.title()).startsWith(name), `the title of /${lang}: ${await visitor.title()}`);
    if (shots) await visitor.screenshot({ path: `${shots}/name-header-${lang}.png` });
    await accessible(visitor, `/${lang}`);
    await visitor.goto(`${BASE}/${lang}/cart`);
    expect((await visitor.title()).endsWith(` · ${name}`), `the title of /${lang}/cart: ${await visitor.title()}`);
  }
  const manifest = await (await visitor.request.get(`${BASE}/manifest.webmanifest`)).json();
  expect(manifest.name === BRAND && manifest.short_name === BRAND, `on a phone's home screen: ${manifest.name}`);
  const code = await visitor.request.get(`${BASE}/en/s/merkato-mobile/qr?download=1`);
  expect(code.headers()['content-disposition'].includes(`filename="${FILE}-merkato-mobile-qr.svg"`), `the QR code's file: ${code.headers()['content-disposition']}`);
  console.log('1 the name and its sign in the header of the smallest phone, the title and the icon');

  const shop = await open('a shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/cart`);
  await signIn(shop, '0911000901');
  await shop.waitForURL((url) => url.pathname === '/en/cart');
  const me = await caller(shop)('GET', '/api/v1/me');
  expect(me.status === 200, `the shop is not signed in: ${me.status}`);
  const id = me.body.sellers.find((one) => one.store_slug === 'merkato-mobile').seller_id;
  for (const lang of ['en', 'am']) {
    await shop.goto(`${BASE}/${lang}/seller/${id}`);
    await header(shop, `/${lang}/seller/…`);
    if (shots) await shop.screenshot({ path: `${shots}/name-seller-${lang}.png` });
  }
  console.log('2 the same in the seller centre');

  const staff = await open('staff');
  await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
  await staff.goto(`${BASE}/en/admin/rules/privacy/print`);
  await main(staff).getByText(`${BRAND} · ${words.en.rules.names.privacy}`).waitFor();
  const [from, to] = [new Date(Date.now() - 6 * 86_400_000), new Date()].map((day) => day.toISOString().slice(0, 10));
  const file = await staff.request.get(`${BASE}/api/v1/admin/exports/seller-orders?first_day=${from}&last_day=${to}`);
  expect(file.status() === 200 && file.headers()['content-disposition'].includes(`filename="${FILE}-seller-orders-`), `the export: ${file.status()} ${file.headers()['content-disposition']}`);
  console.log('3 a printed rule, and the name of a file that staff download');
  nothingElseWentWrong([]);
} finally {
  await browser.close();
}
