// Room for many shops and many goods (D-193), against a running API (8000) and web app (3000) filled by
// scripts/seed_demo.py (DEMO data), on a phone of 360 pixels:
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/room-for-many.mjs [screenshot-folder]
//
// 1. A buyer searches inside one shop, in both languages, with a word and with a filter: only that shop's
//    goods stand there. What it does not have leads to the search in all of MarkX. A long shop's page
//    has the field, and at its end leads there.
// 2. The super administrator, alone with a phone on the first day of a month: the drafts of the month
//    before with their number and their sum; leaves one out, and the sum follows; one press sends the
//    rest, and the list of bills shows them. A month whose drafts are gone has none any more.
// 3. The same person exports a year, line by line: the file has as many lines as MarkX says.
//
// English and Amharic, axe, 320 pixels, letters twice as large. What it offers it takes off sale at
// its end; its bills are of a year of long ago.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, birr, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, signInStaff, until, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const [shots] = process.argv.slice(2);
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
const LANGS = ['am', 'en'];
const words = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const SHOP = 'merkato-mobile';
// A year in which nothing else bills.
const YEAR = 1950 + randomInt(45);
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
  const shot = async (page, name, lang, part = null, block = 'start') => {
    if (!shots) return;
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await page.waitForTimeout(400);
      if (part) await part.first().evaluate((one, at) => one.scrollIntoView({ block: at }), block);
      else await page.evaluate(() => window.scrollTo(0, 0));
      await page.waitForTimeout(150);
      await page.screenshot({ path: `${shots}/room-for-many-${name}-${device}-${lang}.png` });
    }
    await page.setViewportSize(PHONE.viewport);
  };

  // 1. Inside one shop. Its page has the field once it is long: 485 versions of one telephone make it so.
  const MANY = 485;
  python(`
shop, product = db.execute(text("select o.seller_id, v.product_id from offers o join product_variants v on v.id = o.variant_id join stores s using (seller_id) where s.slug = :s and o.status = 'active' order by o.id limit 1"), {"s": sys.argv[1]}).one()
db.execute(text("insert into product_variants (id, product_id, attribute_values, attribute_key, position, is_active) select gen_random_uuid(), :p, '{}', 'room=' || :run || n, 1000 + n, true from generate_series(1, cast(:n as int)) n"), {"p": product, "n": sys.argv[2], "run": sys.argv[3]})
db.execute(text("insert into offers (id, seller_id, variant_id, condition, price_santim, status, price_confirmed_at, stock_confirmed_at) select gen_random_uuid(), :s, id, 'new', 2100000 + position * 100, 'active', now(), now() from product_variants where attribute_key like 'room=%' and is_active"), {"s": shop})
db.execute(text("insert into inventory (offer_id, on_hand, reserved) select o.id, 3, 0 from offers o join product_variants v on v.id = o.variant_id where v.attribute_key like 'room=%' and o.status = 'active'"))`, SHOP, `${MANY}`, `${Date.now()}-`);
  undo.push(() => python(`
db.execute(text("update offers set status = 'removed' where variant_id in (select id from product_variants where attribute_key like 'room=%')"))
db.execute(text("update product_variants set is_active = false where attribute_key like 'room=%'"))`));
  const buyer = await open('a buyer');
  const at = (lang, path) => buyer.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
  let word;
  for (const lang of LANGS) {
    const t = words[lang];
    await at(lang, `/s/${SHOP}`);
    const name = (await main(buyer).getByRole('heading', { level: 1 }).innerText()).trim();
    const field = main(buyer).getByRole('searchbox', { name: said(t.store.searchIn, { name }) });
    await field.waitFor();
    await checked(buyer, `a long shop's page (${lang})`);
    await shot(buyer, 'the-field', lang, field, 'center');
    // Its end: everything that the page can hold, and the way on.
    await at(lang, `/s/${SHOP}?more=19`);
    const on = main(buyer).getByRole('link', { name: t.store.searchAll });
    await main(buyer).getByText(t.store.searchEnd).waitFor();
    await shot(buyer, 'the-end', lang, on, 'center');
    await on.tap();
    await buyer.waitForURL(`${BASE}/${lang}/s/${SHOP}/search`);
    const own = (await caller(buyer)('GET', `/api/v1/search?store=${SHOP}&lang=${lang}`)).body;
    expect(own.total > 0 && own.on_cards.every((card) => card.store_slug === SHOP), 'goods of another shop stand in the search of this one');
    word = own.results[0].name.split(' ')[0];
    const search = main(buyer).getByRole('searchbox');
    await search.fill(word);
    await search.press('Enter');
    await buyer.waitForURL((url) => url.pathname === `/${lang}/s/${SHOP}/search` && url.searchParams.get('q') === word);
    await main(buyer).getByRole('heading', { level: 1 }).filter({ hasText: word }).waitFor();
    const everywhere = (await caller(buyer)('GET', `/api/v1/search?q=${encodeURIComponent(word)}&lang=${lang}`)).body;
    const here = (await caller(buyer)('GET', `/api/v1/search?q=${encodeURIComponent(word)}&store=${SHOP}&lang=${lang}`)).body;
    expect(here.total >= 1 && here.total <= everywhere.total, `${word}: ${here.total} here, ${everywhere.total} in all of MarkX`);
    await checked(buyer, `the search in one shop (${lang})`);
    await shot(buyer, 'in-one-shop', lang);
    // A filter keeps the shop and the word; the shop's level is no choice here.
    await main(buyer).getByRole('button', { name: new RegExp(t.search.filterAndSort) }).tap();
    await buyer.locator('#filters input[name=max]').fill('1');
    expect(await buyer.locator('#filters input[name=level]').count() === 0, "the shop's own level is a filter");
    await buyer.locator('#filters').getByRole('button', { name: t.search.show }).tap();
    await buyer.waitForURL((url) => url.searchParams.get('max') === '1' && url.searchParams.get('q') === word);
    await main(buyer).getByText(t.search.noneFiltered).waitFor();
    // What the shop does not have, another one may.
    await at(lang, `/s/${SHOP}/search?q=xylophone`);
    await main(buyer).getByText(said(t.search.noResults, { query: 'xylophone' })).waitFor();
    await checked(buyer, `nothing in one shop (${lang})`);
    await shot(buyer, 'nothing-in-one-shop', lang);
    await main(buyer).getByRole('link', { name: t.search.everywhere }).tap();
    await buyer.waitForURL(`${BASE}/${lang}/search?q=xylophone`);
  }
  console.log(`1 ${SHOP} is searched with "${word}", from the field and from the end of its page`);

  // 2. The drafts of one month.
  const months = [`${YEAR}-10-01`, `${YEAR}-11-01`];
  python(`
for month in sys.argv[1:]:
    db.execute(text("insert into seller_bills (id, seller_id, month, status, sales_santim, fees_santim, reversals_santim, credit_santim, total_santim) select gen_random_uuid(), seller_id, cast(:m as date), 'draft', 4000000, 120000, 0, 0, 120000 from stores where slug in ('merkato-mobile', 'bole-phone-house', 'piassa-electronics')"), {"m": month})`, ...months);
  const staff = await open('the super administrator');
  await signInStaff(staff, TOTP);
  const call = caller(staff);
  const SETTING = 'billing.markx_payment_details';
  const before = (await call('GET', '/api/v1/admin/settings')).body.find((one) => one.key === SETTING).value;
  await call('PUT', `/api/v1/admin/settings/${SETTING}`, { value: 'telebirr 0911 000 000\nMarkX (DEMO)' });
  undo.push(() => call('PUT', `/api/v1/admin/settings/${SETTING}`, { value: before }));
  const desk = (lang, path) => staff.goto(`${BASE}/${lang}/admin${path}`, { waitUntil: 'networkidle' });
  const page = main(staff);
  const [october, november] = months;
  const asks = (month) => call('GET', `/api/v1/admin/bills/drafts?month=${month}`).then(({ body }) => body.drafts);
  const three = await asks(october);
  expect(three.length === 3, `${three.length} drafts`);
  const sum = (some) => some.reduce((all, one) => all + one.asks_santim, 0);
  for (const lang of LANGS) {
    const t = words[lang].admin;
    await desk(lang, '/bills?status=draft');
    await shot(staff, 'the-bills', lang);
    await page.getByRole('link', { name: t.draftsLink }).tap();
    await staff.waitForURL(`${BASE}/${lang}/admin/bills/send`);
    await desk(lang, `/bills/send?month=${october}`);
    await checked(staff, `the drafts of a month (${lang})`);
    await shot(staff, 'the-drafts', lang);
  }
  const count = page.locator('[data-drafts-count]'), ask = page.locator('[data-drafts-ask]');
  const t = words.en.admin;
  expect(/^3 of 3 drafts/.test(await count.innerText()) && (await ask.innerText()).includes(birr(sum(three))), `${await count.innerText()}: ${await ask.innerText()}`);
  const out = three[1];
  await page.getByRole('checkbox', { name: out.shop_name }).tap();
  const rest = three.filter((one) => one !== out);
  await until(staff, (words_) => document.querySelector('[data-drafts-ask]').textContent.includes(words_), birr(sum(rest)), 'the sum does not follow what is left out');
  await shot(staff, 'one-left-out', 'en');
  await page.getByRole('button', { name: said(t.draftsSend, { count: '2' }) }).tap();
  await page.getByText(said(t.draftsSent, { count: '2' })).waitFor();
  await until(staff, () => /^0 of 1 drafts/.test(document.querySelector('[data-drafts-count]')?.textContent ?? ''), null, 'what was sent still stands among the drafts, or what was left out is chosen again');
  await checked(staff, 'drafts were sent (en)');
  await shot(staff, 'sent', 'en');
  const { bills } = (await call('GET', `/api/v1/admin/bills?month=${october}`)).body;
  expect(bills.filter((one) => one.status === 'sent').length === 2 && bills.find((one) => one.id === out.id).status === 'draft', JSON.stringify(bills.map((one) => one.status)));
  expect((await asks(november)).length === 3, 'drafts of another month went out too');
  await desk('am', `/bills/send?month=${YEAR}-01-01`);
  await page.getByText(words.am.admin.draftsNone).waitFor();
  console.log(`2 two of three drafts are sent with one press, for ${birr(sum(rest))}`);

  // 3. A year, line by line.
  const today = new Date(Date.now() + 3 * 3_600_000).toISOString().slice(0, 10), first = new Date(Date.now() - 364 * 86_400_000).toISOString().slice(0, 10);
  await desk('en', `/exports?first_day=${first}&last_day=${today}`);
  for (const kind of ['seller-orders', 'ledger']) {
    const got = await staff.evaluate(async (path) => {
      const answer = await fetch(path, { headers: { 'X-MarkX-Client': 'web' } });
      return { status: answer.status, rows: Number(answer.headers.get('x-export-rows')), text: await answer.text() };
    }, `/api/v1/admin/exports/${kind}?first_day=${first}&last_day=${today}`);
    expect(got.status === 200 && got.text.trimEnd().split('\r\n').length === got.rows + 1, `${kind}: ${got.rows} are said, ${got.text.trimEnd().split('\r\n').length - 1} are there`);
  }
  const [file] = await Promise.all([staff.waitForEvent('download'), page.getByRole('listitem').filter({ hasText: words.en.admin.exportFees }).getByRole('button').tap()]);
  expect(/^markx-fees-.*\.csv$/.test(file.suggestedFilename()), file.suggestedFilename());
  console.log('3 a year is exported, with as many lines as MarkX says');
} finally {
  const left = [];
  for (const one of undo.reverse()) await Promise.resolve().then(one).catch((error) => left.push(error.message));
  await browser.close();
  if (left.length) console.error(`not put back: ${left.join('; ')}`);
}
nothingElseWentWrong([]);
console.log('room for many: everything as it should be');
