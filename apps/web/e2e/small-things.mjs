// Small things that people would notice (D-192), against a running API (8000) and web app (3000)
// filled by scripts/seed_demo.py (DEMO data), on a phone of 360 pixels:
//
//   node e2e/small-things.mjs [screenshot-folder]
//
// 1. Somebody applies with a shop whose name is Amharic: the form shows its whole link by the sound of
//    the name, follows the name, and leaves alone what the shop writes itself. The shop has that link.
// 2. Five wrong passwords: the page says when Telegram helps, and leads to "Forgot password?".
// 3. The super administrator finds a setting on a phone by an Amharic and by an English word, opens a
//    group, and comes to one setting by its link.
// 4. A shop with an open order cannot be closed: the page names the order and leads to it. There the
//    button says that the shop has packed.
// 5. A digital product is left out of the price list until the shop has said where buyers pay.
//
// English and Amharic, axe, 320 pixels, letters twice as large. What it changes it puts back at its end.
import { spawnSync } from 'node:child_process';
import { randomBytes, randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, connection, expect, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, until, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const [shots] = process.argv.slice(2);
const LANGS = ['am', 'en'];
const words = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const RUN = `${randomInt(1e5, 1e6)}`;
const COVER = 'iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC';
const button = (part, name) => part.getByRole('button', { name, exact: true });
const said = (text, values) => Object.entries(values).reduce((all, [name, value]) => all.replaceAll(`{${name}}`, value), text);

function python(script, ...args) {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys
from sqlalchemy import text
from markx.core.db import session_scope
with session_scope() as db:
${script.trim().split('\n').map((line) => `    ${line}`).join('\n')}`, ...args], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the demo data: ${done.stderr.slice(-700)}`);
  return done.stdout.trim();
}

const browser = await chromium.launch();
const undo = [];
try {
  const open = async (who) => {
    const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
    watch(page, who);
    return page;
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
  const shot = async (page, part, name, lang, block = 'center') => {
    if (!shots) return;
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await page.waitForTimeout(600);
      await part.first().evaluate((one, at) => one.scrollIntoView({ block: at }), block);
      await page.waitForTimeout(150);
      await page.screenshot({ path: `${shots}/small-things-${name}-${device}-${lang}.png` });
    }
    await page.setViewportSize(PHONE.viewport);
  };
  const done = async (answer, what) => {
    const { status, body } = await answer;
    expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
    return body;
  };

  // 1. The link of a shop from its name.
  const applicant = await open('the applicant');
  await applicant.goto(`${BASE}/en/sign-in?next=/en/cart`, { waitUntil: 'networkidle' });
  await signIn(applicant, `0927${RUN}`);
  await applicant.waitForURL(`${BASE}/en/cart`);
  const NAME = `ሰላም ሞባይል ${RUN}`, LINK = `selam-mobayl-${RUN}`;
  const field = (name) => main(applicant).locator(`[name=${name}]`);
  const shown = () => main(applicant).locator('[data-shop-link]');
  for (const lang of LANGS) {
    await applicant.goto(`${BASE}/${lang}/seller`, { waitUntil: 'networkidle' });
    await field('trade_name').fill('ሰላም');
    await until(applicant, () => /^selam(-|$)/.test(document.querySelector('[name=store_slug]').value), null, 'no link from the first word of the name');
    await field('trade_name').fill(NAME);
    await until(applicant, (link) => document.querySelector('[name=store_slug]').value === link, LINK, 'the link does not follow the name');
    expect(await shown().innerText() === `${new URL(BASE).host}/${lang}/s/${LINK}`, 'the link is not shown whole');
    await checked(applicant, `the link of a shop (${lang})`);
    await shot(applicant, shown(), 'link', lang);
    await field('store_slug').fill(`own-link-${RUN}`);
    await field('trade_name').fill(`${NAME} ሁለት`);
    await applicant.waitForTimeout(1_200);
    expect(await field('store_slug').inputValue() === `own-link-${RUN}`, 'what the shop wrote itself is gone');
    // Empty again, it follows the name again.
    await field('store_slug').fill('');
    await field('trade_name').fill(NAME);
    await until(applicant, (link) => document.querySelector('[name=store_slug]').value === link, LINK, 'an empty field does not follow the name');
  }
  // What the shop typed is its own, also where it is what MarkX would write from half of the name.
  await field('store_slug').fill(`sheger-${RUN}`);
  await field('trade_name').fill(`Sheger ${RUN}`);
  await applicant.waitForTimeout(900);
  await field('trade_name').fill(`Sheger ${RUN} Mobile`);
  await applicant.waitForTimeout(900);
  expect(await field('store_slug').inputValue() === `sheger-${RUN}`, 'a link that the shop typed was written over');
  // Without a network the link of an older name never stays behind: the API writes it when it arrives.
  await field('store_slug').fill('');
  await field('trade_name').fill(`${NAME} ሁለት`);
  await until(applicant, () => /-hulet$/.test(document.querySelector('[name=store_slug]').value), null, 'an empty field does not follow the name');
  connection.drop();
  await applicant.route('**/api/v1/seller/link*', (route) => route.abort('connectionfailed'));
  await field('trade_name').fill(NAME);
  await applicant.waitForTimeout(900);
  expect(await field('store_slug').inputValue() === '' && await shown().innerText() === '', 'the link of an older name is still there');
  await applicant.unroute('**/api/v1/seller/link*');
  connection.back();
  await field('trade_name').fill(`${NAME} `);
  await until(applicant, (link) => document.querySelector('[name=store_slug]').value === link, LINK, 'the link does not come with the network');
  await field('trade_name').fill(NAME);
  await until(applicant, (link) => document.querySelector('[name=store_slug]').value === link, LINK, 'the link is gone');
  // What the phone kept (D-156) has the link too, shows it whole, and it still follows the name.
  const again = async (link, what) => {
    await applicant.reload({ waitUntil: 'networkidle' });
    await until(applicant, (one) => document.querySelector('[data-shop-link]').textContent.endsWith(`/s/${one}`), link, `${what}: the link is not shown after the page came again`);
    expect(await field('store_slug').inputValue() === link, `${what}: the field has another link`);
  };
  await again(LINK, 'the link that MarkX wrote');
  expect(await field('trade_name').inputValue() === NAME, 'the phone kept no name');
  await field('trade_name').fill(`${NAME} ሁለት`);
  await until(applicant, (link) => document.querySelector('[name=store_slug]').value === link, `${LINK}-hulet`, 'the link does not follow after the page came again');
  // What the shop typed stays its own then too, also where MarkX would write the same from half of the name.
  for (const mine of [`own-link-${RUN}`, `sheger-${RUN}`]) {
    await field('store_slug').fill(mine);
    await field('trade_name').fill(`Sheger ${RUN}`);
    await again(mine, 'the link that the shop typed');
    await field('trade_name').fill(`Sheger ${RUN} Phones`);
    await applicant.waitForTimeout(1_200);
    expect(await field('store_slug').inputValue() === mine, 'after the page came again, a link that the shop typed was written over');
  }
  await field('store_slug').fill('');
  await field('trade_name').fill(NAME);
  await until(applicant, (link) => document.querySelector('[name=store_slug]').value === link, LINK, 'an empty field does not follow the name');
  await field('legal_name').fill('Selam Mobile PLC (DEMO)');
  await field('tin').fill(`8${RUN}${RUN.slice(0, 3)}`);
  await field('contact_phone').fill('0911223344');
  await main(applicant).getByLabel(words.en.seller.shopTown).fill('Adama');
  await main(applicant).getByRole('button', { name: /Adama/ }).or(main(applicant).getByRole('option', { name: /Adama/ })).first().tap();
  await field('shop_address').fill('Beside the bus station, shop 3 (demo)');
  await button(main(applicant), words.en.seller.applySend).tap();
  await applicant.waitForURL(/\/en\/seller\/[0-9a-f-]{36}$/);
  const mine = (await done(caller(applicant)('GET', '/api/v1/me'), 'me')).sellers[0];
  expect(mine.store_slug === LINK, `the shop has the link ${mine.store_slug}`);
  undo.push(() => done(caller(applicant)('POST', `/api/v1/seller/${mine.seller_id}/close`), 'the application is withdrawn'));
  console.log(`1 ${NAME}: ${mine.store_slug}`);

  // 2. Too many wrong passwords.
  const visitor = await open('a visitor');
  const refused = [];
  for (const lang of LANGS) {
    const t = words[lang], e = t.email;
    await visitor.goto(`${BASE}/${lang}/sign-in`, { waitUntil: 'networkidle' });
    await visitor.fill('input[name=email]', `nobody.${RUN}.${lang}@example.com`);
    for (let tries = 0; ; tries += 1) {
      expect(tries < 8, 'the pause never comes');
      await visitor.fill('input[name=password]', `guess ${tries} ${RUN}`);
      const answered = visitor.waitForResponse((one) => one.url().endsWith('/auth/email/sign-in'));
      await button(main(visitor), e.continue).tap();
      const status = (await answered).status();
      refused.push(['a visitor', status]);
      if (status === 429) break;
    }
    const alert = main(visitor).getByRole('alert').filter({ hasText: said(e.pausedHelp, { minutes: '' }).split('  ')[1] ?? e.forgot });
    await alert.waitFor();
    const text = await alert.innerText();
    expect(text.includes(e.forgot.replace('?', '')), `the way for everybody else is not named: ${text}`);
    await checked(visitor, `too many wrong passwords (${lang})`);
    await shot(visitor, alert, 'too-many-tries', lang);
    await main(visitor).getByRole('link', { name: e.forgot }).tap();
    await visitor.waitForURL(`${BASE}/${lang}/forgot-password`);
  }
  console.log('2 after too many wrong passwords the page says what helps');

  // 3. A setting on a phone.
  const boss = await open('the super administrator');
  const codes = await signInStaff(boss, process.env.MARKX_DEMO_TOTP_SECRET);
  const cards = () => main(boss).locator('li[id*="."]:visible');
  for (const lang of LANGS) {
    const a = words[lang].admin;
    await boss.goto(`${BASE}/${lang}/admin/settings`, { waitUntil: 'networkidle' });
    const groups = main(boss).locator('[data-group]');
    expect(await groups.count() === 13 && await cards().count() === 0, 'the groups are not closed at first');
    await checked(boss, `the settings in groups (${lang})`);
    await shot(boss, main(boss).locator('[data-find-setting]'), 'settings', lang);
    for (const typed of ['የሂሳብ መጠየቂያ', 'monthly bill']) {
      await main(boss).locator('[data-find-setting]').fill(typed);
      await main(boss).locator('li[id="billing.due_days"]').waitFor();
      const count = await cards().count();
      expect(count > 0 && count < 30, `"${typed}" finds ${count} settings`);
      await main(boss).getByRole('status').getByText(said(a.settingFound, { count })).waitFor();
    }
    await checked(boss, `a setting is found (${lang})`);
    await shot(boss, main(boss).locator('[data-find-setting]'), 'setting-found', lang, 'start');
    // A group that is closed meanwhile is open again for the next word.
    await groups.locator('summary').filter({ visible: true }).first().tap();
    await main(boss).locator('li[id="billing.due_days"]').waitFor({ state: 'hidden' });
    await boss.waitForTimeout(200);
    await main(boss).locator('[data-find-setting]').fill('billing.due');
    await main(boss).locator('li[id="billing.due_days"]').waitFor();
    await main(boss).locator('[data-find-setting]').fill('zzzz');
    await main(boss).getByText(a.settingNone).waitFor();
    await main(boss).locator('[data-find-setting]').fill('');
    expect(await cards().count() === 0, 'the groups stay open after the search');
    await main(boss).locator('[data-group="delivery"] summary').tap();
    await main(boss).locator('li[id="delivery.max_fee_santim"]').waitFor();
    // By its link, as a message of D-190 and the page of the bills lead there.
    await boss.goto(`${BASE}/${lang}/admin`);
    await boss.goto(`${BASE}/${lang}/admin/settings#billing.markx_payment_details`);
    const card = main(boss).locator('li[id="billing.markx_payment_details"]');
    await card.waitFor();
    await until(boss, () => {
      const { top, bottom } = document.getElementById('billing.markx_payment_details').getBoundingClientRect();
      return top >= 0 && top < window.innerHeight && bottom > 0;
    }, null, 'the link does not lead to its setting');
  }
  console.log('3 a setting is found by its words, and by its link');

  // 4. A shop that cannot be closed yet.
  const owner = await open('the owner');
  await owner.goto(`${BASE}/en/sign-in?next=/en/cart`, { waitUntil: 'networkidle' });
  await signIn(owner, SHOPS['bole-phone-house']);
  await owner.waitForURL(`${BASE}/en/cart`);
  const asOwner = caller(owner);
  const { seller_id: shop } = (await done(asOwner('GET', '/api/v1/me'), 'me')).sellers[0];
  const own = `/api/v1/seller/${shop}`;
  const buyer = await open('the buyer');
  await buyer.goto(`${BASE}/en/sign-in?next=/en/cart`, { waitUntil: 'networkidle' });
  await signIn(buyer, `0928${RUN}`);
  await buyer.waitForURL(`${BASE}/en/cart`);
  const asBuyer = caller(buyer);
  const offer = (await done(asOwner('GET', `${own}/offers?limit=100`), 'its offers')).find((one) => one.status === 'active' && one.available > 1 && !one.digital_delivery && one.made_to_order_days === null && one.price_santim < 2_000_000);
  expect(offer, 'the shop has nothing that somebody new may order');
  await done(asBuyer('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart');
  const area = (await done(asBuyer('GET', '/api/v1/delivery/zones'), 'the areas')).find((zone) => zone.areas.length).areas[0];
  const address = await done(asBuyer('POST', '/api/v1/me/addresses', { recipient_name: 'Hana (DEMO)', phone: `0928${RUN}`, delivery_area_id: area.id, landmark: 'Behind the demo school' }), 'the address');
  const deliveries = [{ store_slug: 'bole-phone-house', method: 'seller_rider' }];
  const quote = await done(asBuyer('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries }), 'the quote');
  const order = await done(asBuyer('POST', '/api/v1/checkout?lang=en', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `small-things-${randomBytes(9).toString('hex')}` }), 'the order');
  const [part] = order.seller_orders;
  undo.push(() => done(asBuyer('POST', `/api/v1/me/orders/${order.id}/seller-orders/${part.id}/cancel`, {}), 'the order is cancelled'));
  await done(asOwner('POST', `${own}/orders/${part.id}/confirm`, {}), 'the shop accepts');
  for (const lang of LANGS) {
    const s = words[lang].seller;
    await owner.goto(`${BASE}/${lang}/seller/${shop}#close`, { waitUntil: 'networkidle' });
    const fold = main(owner).locator('details#close');
    if (!(await fold.evaluate((one) => one.open))) await fold.locator('summary').tap();
    await fold.locator('input[name=confirm]').check();
    await button(fold, s.closeSend).tap();
    const named = fold.locator('[data-open-orders]');
    await named.getByRole('link', { name: order.code }).waitFor();
    await checked(owner, `a shop that cannot be closed (${lang})`);
    await shot(owner, named, 'cannot-close', lang);
    await named.getByRole('link', { name: order.code }).tap();
    await owner.waitForURL(`${BASE}/${lang}/seller/${shop}/orders/${part.id}`);
    await button(main(owner), s.markReady).waitFor();
    await shot(owner, button(main(owner), s.markReady), 'packed', lang);
  }
  expect((await done(asOwner('GET', own), 'the shop')).status === 'active', 'the shop was closed');
  console.log(`4 the shop reads that ${order.code} is open, and goes there`);

  // 5. A digital product in the price list. The shop has not said where buyers pay, whatever another
  // journey did before.
  const before = python(`
rows = db.execute(text("update seller_buyer_payment_accounts set status = 'replaced' where seller_id = :s and status = 'active' returning id"), {"s": sys.argv[1]}).scalars()
print(next(iter(rows), ''))`, shop);
  undo.push(() => before && python(`db.execute(text("update seller_buyer_payment_accounts set status = 'active' where id = :i"), {"i": sys.argv[1]})`, before));
  const listing = await owner.evaluate(async ([id, run, cover]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const categories = await (await fetch('/api/v1/catalog/categories?lang=en')).json();
    const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
    const form = new FormData();
    form.append('listing', JSON.stringify({
      category_id: all(categories).at(-1).id, title_en: `Course code ${run} (DEMO)`, title_am: `የኮርስ ኮድ ${run} (DEMO)`, description_en: 'A made-up licence key for the demo.', condition: 'new', handmade: false,
      price_santim: 15000, quantity: 0, digital_delivery: 'key', delivers_by_seller_rider: false, offers_shop_collection: false, accepts_banned_list: true,
    }));
    form.append('photos', new Blob([Uint8Array.from(atob(cover), (c) => c.charCodeAt(0))], { type: 'image/png' }), 'cover.png');
    const answer = await fetch(`/api/v1/seller/${id}/listings?lang=en`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
    return { status: answer.status, body: await answer.json() };
  }, [shop, RUN, COVER]);
  expect(listing.status === 201, `the listing: ${listing.status} ${JSON.stringify(listing.body)}`);
  undo.push(() => done(asOwner('POST', `${own}/listings/${listing.body.product_id}/end`), 'the listing ends'));
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(worker.status === 0, `the worker pass failed: ${worker.stderr.slice(-400)}`);
  for (const lang of LANGS) {
    const t = words[lang];
    await owner.goto(`${BASE}/${lang}/seller/${shop}/price-list`, { waitUntil: 'networkidle' });
    const left = main(owner).locator('[data-left-out] > li').filter({ hasText: RUN });
    await left.waitFor();
    expect(!(await main(owner).locator('[data-price-list]').innerText()).includes(RUN), 'it stands in the list, and nobody could pay for it');
    await checked(owner, `what waits for where buyers pay (${lang})`);
    await shot(owner, left, 'nowhere-to-pay', lang);
    await left.getByRole('link', { name: t.digitalPay.navLabel }).tap();
    await owner.waitForURL(`${BASE}/${lang}/seller/${shop}/buyers-pay`);
  }
  await done(asOwner('PUT', `${own}/buyer-payment-account`, { kind: 'telebirr', account_name: 'Bole Phone House (DEMO)', account_number: '0911000999' }), 'where buyers pay');
  undo.push(() => python(`db.execute(text("update seller_buyer_payment_accounts set status = 'replaced' where seller_id = :s and status = 'active'"), {"s": sys.argv[1]})`, shop));
  await owner.goto(`${BASE}/en/seller/${shop}/price-list`, { waitUntil: 'networkidle' });
  await main(owner).locator('[data-price-list]').getByText(new RegExp(`Course code ${RUN}`)).waitFor();
  console.log('5 a digital product stands in the price list once the shop has said where buyers pay');

  nothingElseWentWrong([
    ...refused, ...Array(codes).fill(['the super administrator', 401]),
    ['the owner', 409], ['the owner', 409],
  ]);
} finally {
  for (const back of undo.reverse()) await Promise.resolve(back()).catch((error) => console.error(String(error)));
  await browser.close();
}
console.log('small things: everything as it should be');
