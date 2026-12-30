// A price list for a shop's own channel (D-188), on a 360-pixel phone with a touch screen, in a real browser
// against a running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   node e2e/price-list.mjs [screenshot-folder]
//
// 1. Beside its products a shop presses one button and reads the list as it will stand: every line is
//    what a buyer finds on the shop's page, at that price, and nothing else is in it.
// 2. It copies the list, and shares it: the phone is given the words alone, with the shop's link at their end.
// 3. In the other language, and of one category; also without any script.
// 4. What is left out stands below with its reason, and the way to it: one press later it is in the list.
// 5. The shop is away: there is no list, and the page says why. Back, it is there again.
// 6. "Share your shop" and the shop's public share page lead its own people there, and nobody else.
//
// In English and in Amharic, with the accessibility check. At the end the shop is as before.
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, birr, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, same, SHOPS, signIn, watch, weigh, weightOf } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const LANGS = ['am', 'en'];
const WORDS = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const { en } = WORDS;
const SHOP = 'piassa-electronics';
const ALL_DAY = { open: '00:00', close: '24:00' };
const price = { en: birr, am: (santim) => `${birr(santim).slice(4)} ብር` };

const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.addStyleTag({ content: '.bottom-bar, .buy-bar { position: static !important; }' });
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(200);
    await page.screenshot({ path: `${shots}/price-list-${name}-${device}-${lang}.png`, fullPage: true });
  }
};
const checked = async (page, label) => {
  await accessible(page, label);
  await fits(page, label);
  await page.setViewportSize({ width: 320, height: 640 });
  await fits(page, `${label}, 320 pixels`);
  await page.setViewportSize(PHONE.viewport);
  await letters(page, 2);
  await fits(page, `${label}, letters twice as large`);
  await letters(page, 1);
};
const done = async (answer, what) => {
  const { status, body } = await answer;
  expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
  return body;
};
const browser = await chromium.launch();
try {
  const context = await browser.newContext(PHONE);
  // What the page gives to the phone for sharing; the phone itself is not here.
  await context.addInitScript(() => { navigator.share = async (data) => { window.shared = data; }; });
  await context.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: BASE });
  const shop = await context.newPage();
  watch(shop, 'the shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/seller`);
  await signIn(shop, SHOPS[SHOP]);
  await shop.waitForURL((url) => !url.pathname.endsWith('/sign-in'));
  const ask = caller(shop);
  const id = (await done(ask('GET', '/api/v1/me'), 'the shop')).sellers.find((one) => one.store_slug === SHOP).seller_id;
  const path = `/seller/${id}/price-list`;
  const list = shop.locator('[data-price-list]');
  const lines = async (page = shop) => (await page.locator('[data-price-list]').innerText()).replaceAll('\u00a0', ' ').split('\n').filter((line) => line.startsWith('• '));
  /** What a buyer can order on the shop's page now: the name and the price of each. */
  const page = async (lang) => (await done(ask('GET', `/api/v1/catalog/stores/${SHOP}/offers?lang=${lang}&limit=500`), 'the page')).filter((one) => one.in_stock && one.takes_orders);
  const like = async (lang) => {
    const found = (await lines()).map((line) => [line.slice(2).split(/ \(| – /)[0], line.split(' – ').at(-1)]).sort();
    const there = (await page(lang)).map((one) => [one.product_name.split(' (')[0], price[lang](one.price_santim)]).sort();
    expect(there.length > 1 && same(found, there), `the list (${lang}) is not what buyers can order: ${JSON.stringify([found, there])}`);
  };
  await done(ask('PUT', `/api/v1/seller/${id}/hours`, { week: Array(7).fill(ALL_DAY) }), 'the hours');
  await done(ask('POST', `/api/v1/seller/${id}/offers/check-in`, {}), 'the prices');

  // 1. One press.
  await shop.goto(`${BASE}/en/seller/${id}/offers`, { waitUntil: 'networkidle' });
  await main(shop).getByRole('link', { name: en.seller.priceListTitle, exact: true }).tap();
  await shop.waitForURL(`${BASE}/en${path}`);
  await list.waitFor();
  for (const lang of LANGS) {
    const s = WORDS[lang].seller;
    await shop.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
    await like(lang);
    const text = await list.innerText();
    expect(text.startsWith('Piassa Electronics\n') && text.trim().endsWith(`\n${BASE}/${lang}/s/${SHOP}`), `the list begins or ends with something else: ${text}`);
    for (const words of [s.priceListTitle, s.priceListLead, s.priceListHere, s.priceListShareHint, s.priceListOpens, s.priceListLeftLead]) await main(shop).getByText(words, { exact: true }).waitFor();
    await checked(shop, `the price list (${lang})`);
    await shot(shop, 'list', lang);
    await shop.goto(`${BASE}/${lang}/seller/${id}/offers`, { waitUntil: 'networkidle' });
    await checked(shop, `the offers (${lang})`);
    await shot(shop, 'beside-the-products', lang);
  }
  console.log('1 one press, and the list is what buyers can order on the page of the shop, at its prices');

  // 2. Into the channel.
  await shop.goto(`${BASE}/en${path}`, { waitUntil: 'networkidle' });
  const text = await list.textContent();
  await main(shop).getByRole('button', { name: en.seller.priceListCopy, exact: true }).tap();
  await main(shop).getByText(en.seller.priceListCopied, { exact: true }).waitFor();
  expect(await shop.evaluate(() => navigator.clipboard.readText()) === text, 'something else was copied');
  await main(shop).getByRole('button', { name: en.share.telegram, exact: true }).tap();
  await shop.waitForFunction(() => window.shared);
  expect(same(await shop.evaluate(() => window.shared), { text }), 'something else was shared');
  // A browser that has nothing for sharing copies it and says so.
  await shop.evaluate(async () => { navigator.share = undefined; await navigator.clipboard.writeText(''); });
  await main(shop).getByRole('button', { name: en.share.telegram, exact: true }).tap();
  await main(shop).getByText(en.seller.priceListCopied, { exact: true }).waitFor();
  expect(await shop.evaluate(() => navigator.clipboard.readText()) === text, 'without sharing nothing was copied');
  console.log('2 copied and shared exactly as it stands, with the link of the shop at the end');

  // 3. Another language and one category, with and without a script.
  const { groups } = await done(ask('GET', `/api/v1${path}?lang=en`), 'the categories');
  const [group] = groups;
  const choose = async (on) => {
    await on.goto(`${BASE}/en${path}`);
    await on.locator('select[name=list]').selectOption('am');
    await on.locator('select[name=category]').selectOption(group.slug);
    await main(on).getByRole('button', { name: en.seller.priceListMake, exact: true }).tap();
    await on.waitForURL((url) => url.searchParams.get('list') === 'am' && url.searchParams.get('category') === group.slug);
    await on.locator('[data-price-list][lang=am]').waitFor();
    expect((await lines(on)).length === group.count, `the list of one category has ${(await lines(on)).length} lines and not ${group.count}`);
    expect((await on.locator('[data-price-list]').innerText()).trim().endsWith(`/am/s/${SHOP}`), 'the list in Amharic leads elsewhere');
    expect(await on.locator('select[name=list]').inputValue() === 'am' && await on.locator('select[name=category]').inputValue() === group.slug, 'the choice is forgotten');
  };
  await choose(shop);
  const plain = await browser.newContext({ ...PHONE, javaScriptEnabled: false, storageState: await context.storageState() });
  const bare = await plain.newPage();
  await choose(bare);
  // (A search for words does not look into this part of a page.)
  const told = await bare.evaluate(() => [...document.querySelectorAll('main noscript')].filter((one) => one.getBoundingClientRect().height > 20).map((one) => one.innerText.trim()));
  expect(same(told, [en.seller.priceListNoScript]), `without a script the page says: ${JSON.stringify(told)}`);
  await plain.close();
  console.log('3 in Amharic, of one category, also without a script');

  // 4. What is left out.
  const offers = await done(ask('GET', `/api/v1/seller/${id}/offers?lang=en&newest_first=true`), 'the offers');
  const [first, second] = offers.filter((one) => one.status === 'active' && one.available > 0);
  await done(ask('POST', `/api/v1/seller/${id}/offers/${first.id}/pause`, {}), 'pause');
  await done(ask('PUT', `/api/v1/seller/${id}/offers/${second.id}/stock`, { on_hand: second.reserved }), 'sold out');
  const left = (await done(ask('GET', `/api/v1${path}?lang=en`), 'the list')).left_out;
  expect(left.find((one) => one.offer_id === first.id)?.reason === 'paused' && left.find((one) => one.offer_id === second.id)?.reason === 'sold_out', `the reasons: ${JSON.stringify(left)}`);
  for (const lang of LANGS) {
    await shop.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
    await like(lang);
    const said = (await done(ask('GET', `/api/v1${path}?lang=${lang}`), 'the list')).left_out;
    expect(await shop.locator('[data-left-out] > li').count() === said.length, 'not every one that is left out is named');
    for (const one of said) await shop.locator('[data-left-out]').getByText(one.words, { exact: true }).first().waitFor();
    await checked(shop, `what is left out (${lang})`);
    await shot(shop, 'left-out', lang);
  }
  await shop.locator('[data-left-out] > li').filter({ hasText: left.find((one) => one.offer_id === first.id).words }).getByRole('link', { name: en.seller.priceListOpenOffer, exact: true }).tap();
  await shop.waitForURL((url) => url.pathname.endsWith('/offers') && url.searchParams.has('before'));
  // The list of offers begins with it.
  const row = main(shop).locator('li', { has: shop.locator('[data-stock]') }).first();
  await row.getByRole('button', { name: en.seller.resume, exact: true }).tap();
  await row.getByRole('button', { name: en.seller.pause, exact: true }).waitFor();
  await done(ask('PUT', `/api/v1/seller/${id}/offers/${second.id}/stock`, { on_hand: second.on_hand }), 'the stock');
  await shop.goto(`${BASE}/en${path}`, { waitUntil: 'networkidle' });
  await like('en');
  const back = (await done(ask('GET', `/api/v1${path}?lang=en`), 'the list')).left_out.map((one) => one.offer_id);
  expect(!back.includes(first.id) && !back.includes(second.id), 'what is on sale again is still left out');
  console.log('4 what is left out says why, and leads to what brings it back');

  // 5. Away.
  const day = new Date(Date.now() + 3 * 3_600_000 + 5 * 86_400_000).toISOString().slice(0, 10);
  await done(ask('PUT', `/api/v1/seller/${id}/away`, { back_on: day }), 'away');
  for (const lang of LANGS) {
    await shop.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
    const why = (await done(ask('GET', `/api/v1${path}?lang=${lang}`), 'why')).words;
    await main(shop).getByText(why, { exact: true }).waitFor();
    expect(await list.count() === 0 && await main(shop).getByRole('button').count() === 0, 'there is something to copy although nobody can order');
    await checked(shop, `no price list (${lang})`);
    await shot(shop, 'away', lang);
  }
  await main(shop).getByRole('link', { name: en.hours.menu, exact: true }).tap();
  await shop.waitForURL(`${BASE}/en/seller/${id}/hours`);
  await main(shop).getByRole('button', { name: en.hours.back, exact: true }).tap();
  await main(shop).getByText(en.hours.isBack).first().waitFor();
  await shop.goto(`${BASE}/en${path}`, { waitUntil: 'networkidle' });
  await like('en');
  console.log('5 away: the page says why there is no list; back, it is there again');

  // 6. "Share your shop".
  const visitor = await (await browser.newContext(PHONE)).newPage();
  watch(visitor, 'a visitor');
  for (const lang of LANGS) {
    for (const [name, where] of [['store', `/seller/${id}/store`], ['share', `/s/${SHOP}/share`]]) {
      await shop.goto(`${BASE}/${lang}${where}`, { waitUntil: 'networkidle' });
      expect(await main(shop).locator(`a[href="/${lang}${path}"]`).count() === 1, `${where} (${lang}) does not lead to the price list`);
      await checked(shop, `${where} (${lang})`);
      await shot(shop, name, lang);
    }
    await visitor.goto(`${BASE}/${lang}/s/${SHOP}/share`, { waitUntil: 'networkidle' });
    expect(await visitor.locator('a[href*="price-list"]').count() === 0, 'a visitor is led to the price list of a shop');
    await shop.goto(`${BASE}/${lang}/selling`, { waitUntil: 'networkidle' });
    await main(shop).getByText(WORDS[lang].guide.price5, { exact: true }).waitFor();
  }
  console.log('6 the shop finds it where it shares its page; a visitor does not see it');

  const heavy = await weigh(browser, await context.storageState(), `/am${path}`);
  expect(heavy.all <= 210 && heavy.script <= 170, `over the page-weight budget: ${weightOf(heavy)}`);
  console.log(`  ${weightOf(heavy)}`);
  nothingElseWentWrong([]);
  console.log('all steps passed');
} finally {
  await browser.close();
}
