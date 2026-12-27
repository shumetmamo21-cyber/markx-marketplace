// Ask the shop before buying (D-172), in a real browser against a running API (8000) and web app (3000)
// filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/ask-the-shop.mjs [screenshot-folder]
//
// 1. A visitor writes a question on a product's page, signs in on the way, and finds the words again.
// 2. A phone number and a website are not taken, and the page says why. The question goes to one shop.
// 3. The shop finds it in the Seller centre, without a name or a number, and answers it on its phone.
// 4. Everybody reads both on the product's page; "Only I read the answer" stands there for one alone.
// 5. Somebody reports it, staff take it down and put it back. A shop with a question that waits for more
//    than a day stands in "Shops to call".
//
// English and Amharic, axe on every page, 320 pixels, letters twice as large.
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';

import { accessible, BASE, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch, weigh, weightOf } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const STORE = 'merkato-mobile';
const PRODUCT = 'tecno-spark-20';
const run = randomInt(1e5, 1e6);
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const q = words.en.questions;
const QUESTION = `Is the box of number ${run} still closed?`;
const ANSWER = 'Yes. It is closed, and the charger is inside.';
const PRIVATE = `ለልጄ ስጦታ ነው፦ ${run} ሰማያዊ አለ?`;

/** Makes a question older, as time does. */
function daysAgo(id, days) {
  const done = spawnSync('uv', ['run', 'python', '-c', `
import sys
from datetime import timedelta
from sqlalchemy import text
from markx.core.db import session_scope
with session_scope() as db:
    db.execute(text("update product_questions set created_at = created_at - cast(:ago as interval) where id = cast(:id as uuid)"), {"id": sys.argv[1], "ago": f"{sys.argv[2]} days"})
`, id, String(days)], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the question was not made older: ${done.stderr.slice(-400)}`);
}

const browser = await chromium.launch();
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
  const shot = async (page, part, name, lang) => {
    if (!shots) return;
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await page.waitForTimeout(300);
      const file = `${shots}/ask-the-shop-${name}-${device}-${lang}.png`;
      // A part of the page, without the bars that stay in sight.
      if (part) await part.screenshot({ path: file, style: 'header { position: static !important } .bottom-bar, .buy-bar { display: none !important }' });
      else await page.screenshot({ path: file, fullPage: true });
    }
  };
  const section = (page) => main(page).locator('section[aria-labelledby=questions]');
  const productPage = (lang) => `${BASE}/${lang}/p/${PRODUCT}`;

  // 1. The words are written first, and signed in for afterwards.
  const buyer = await open('the buyer');
  for (const lang of ['am', 'en']) {
    const t = words[lang].questions;
    await buyer.goto(productPage(lang), { waitUntil: 'networkidle' });
    await section(buyer).getByRole('button', { name: t.ask, exact: true }).tap();
    await section(buyer).locator('textarea[name=question]').fill(lang === 'en' ? QUESTION : 'ሳጥኑ ገና ተዘግቷል?');
    await checked(buyer, `asking (${lang})`);
    await shot(buyer, section(buyer), 'form', lang);
  }
  await section(buyer).locator('select[name=store]').selectOption(STORE);
  await section(buyer).getByRole('button', { name: q.signIn, exact: true }).tap();
  await buyer.waitForURL((url) => url.pathname === '/en/sign-in');
  const phone = `0911${String(run).padStart(6, '0')}`;
  await signIn(buyer, phone);
  await buyer.waitForURL((url) => url.pathname === `/en/p/${PRODUCT}`);
  await section(buyer).getByText(q.back).waitFor();
  const field = section(buyer).locator('textarea[name=question]');
  expect(await field.inputValue() === QUESTION, `the words after signing in: ${await field.inputValue()}`);
  expect(await section(buyer).locator('select[name=store]').inputValue() === STORE, 'the shop that was chosen is another one now');
  console.log('1 a visitor writes a question, signs in on the way, and finds the words and the shop again');

  // 2. What leads elsewhere is not taken.
  const send = section(buyer).getByRole('button', { name: q.send, exact: true });
  for (const never of ['Call me on 0911 22 33 44', 'Is it like on myshop.com?']) {
    await field.fill(never);
    await send.tap();
    await section(buyer).getByRole('alert').filter({ hasText: words.en.apiErrors.question_leads_elsewhere }).waitFor();
    await buyer.waitForTimeout(1100);
  }
  await checked(buyer, 'a question that is not taken');
  await shot(buyer, section(buyer), 'refused', 'en');
  await buyer.goto(productPage('am'), { waitUntil: 'networkidle' });
  const amharic = words.am.questions;
  await field.fill('በ 0911 22 33 44 ይደውሉልኝ');
  await section(buyer).getByRole('button', { name: amharic.send, exact: true }).tap();
  await section(buyer).getByRole('alert').filter({ hasText: words.am.apiErrors.question_leads_elsewhere }).waitFor();
  await shot(buyer, section(buyer), 'refused', 'am');
  // Until they are sent the words stay in this tab, and open the form by themselves.
  await buyer.goto(productPage('en'), { waitUntil: 'networkidle' });
  await field.fill(QUESTION);
  await send.tap();
  await section(buyer).getByText(q.sent).waitFor();
  await section(buyer).getByText(q.waits).waitFor();
  const asBuyer = caller(buyer);
  const ask = async (question, only_for_me, store_slug = STORE) => {
    const made = await asBuyer('POST', `/api/v1/catalog/products/${PRODUCT}/questions`, { store_slug, question, only_for_me, idempotency_key: `journey-ask-${run}-${store_slug}-${only_for_me}` });
    expect(made.status === 201, `asking: ${made.status} ${JSON.stringify(made.body)}`);
    return made.body[0].id;
  };
  const visitor = await open('a visitor');
  await visitor.goto(productPage('en'), { waitUntil: 'networkidle' });
  expect(!(await main(visitor).innerText()).includes(QUESTION), 'a question without an answer stands on the page');
  console.log('2 a phone number and a website are not taken; the question waits for one shop, and nobody else reads it yet');

  // 3. The shop, on its phone.
  const shop = await open('the shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/account`);
  await signIn(shop, SHOPS[STORE]);
  await shop.waitForURL((url) => url.pathname === '/en/account');
  const seller = (await caller(shop)('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === STORE).seller_id;
  await shop.goto(`${BASE}/en/seller/${seller}`, { waitUntil: 'networkidle' });
  await main(shop).getByRole('link', { name: new RegExp(`${q.waitOne}|\\d+ ${q.waitCount.split('{count} ')[1]}`) }).tap();
  await shop.waitForURL(`${BASE}/en/seller/${seller}/questions`);
  const card = () => main(shop).locator('[data-question]').filter({ hasText: QUESTION });
  await card().waitFor();
  const seen = await main(shop).innerText();
  for (const never of [phone, phone.slice(1), String(run) + '@']) expect(!seen.includes(never), `the shop reads “${never}”`);
  for (const lang of ['am', 'en']) {
    await shop.goto(`${BASE}/${lang}/seller/${seller}/questions`, { waitUntil: 'networkidle' });
    await card().waitFor();
    await checked(shop, `the shop's questions (${lang})`);
    await shot(shop, null, 'shop', lang);
  }
  await card().getByLabel(q.answer).fill('Write to @merkato_mobile');
  await card().getByRole('button', { name: q.answerSend }).tap();
  await card().getByRole('alert').filter({ hasText: words.en.apiErrors.question_leads_elsewhere }).waitFor();
  await shop.waitForTimeout(1100);
  await card().getByLabel(q.answer).fill(ANSWER);
  await card().getByRole('button', { name: q.answerSend }).tap();
  await main(shop).locator('section[aria-labelledby=answered] [data-question]').filter({ hasText: QUESTION }).waitFor();
  console.log('3 the shop finds it on its first page, sees no name and no number, and answers on its phone');

  // 4. Everybody reads it, and one thing only one person.
  const second = await ask(PRIVATE, true);
  await shop.reload({ waitUntil: 'networkidle' });
  const other = main(shop).locator(`[data-question="${second}"]`);
  await other.getByText(q.shopPrivate).waitFor();
  await other.getByLabel(q.answer).fill('አዎ፣ ሰማያዊ አለ።');
  await other.getByRole('button', { name: q.answerSend }).tap();
  await main(shop).locator('section[aria-labelledby=answered]').getByText(PRIVATE).waitFor();
  for (const lang of ['am', 'en']) {
    await visitor.goto(productPage(lang), { waitUntil: 'networkidle' });
    const all = await section(visitor).innerText();
    expect(all.includes(QUESTION) && all.includes(ANSWER), `everybody reads both (${lang}): ${all}`);
    expect(!all.includes(PRIVATE), 'what is only for one stands on the page for everybody');
    await checked(visitor, `questions and answers (${lang})`);
    await shot(visitor, section(visitor), 'answered', lang);
    await buyer.goto(productPage(lang), { waitUntil: 'networkidle' });
    await section(buyer).getByText(PRIVATE).waitFor();
    await checked(buyer, `one's own questions (${lang})`);
    await shot(buyer, section(buyer), 'mine', lang);
  }
  const heavy = [await weigh(browser, await visitor.context().storageState(), `/am/p/${PRODUCT}`), await weigh(browser, await buyer.context().storageState(), `/am/p/${PRODUCT}`), await weigh(browser, await shop.context().storageState(), `/am/seller/${seller}/questions`)];
  expect(heavy.every(({ all, script }) => all <= 210 && script <= 170), `over the page-weight budget:\n  ${heavy.map(weightOf).join('\n  ')}`);
  console.log(`4 question and answer stand on the product's page without a name; “${q.onlyForMe}” stands there for one alone. ${heavy.map(weightOf).join('; ')}`);

  // 5. Reported, taken down, put back; and a question that waits too long.
  const standing = section(visitor).locator('[data-question]').filter({ hasText: QUESTION });
  await standing.getByText(words.en.report.question).tap();
  await standing.getByRole('button', { name: words.en.report.send }).tap();
  await standing.getByText(words.en.report.thanks).waitFor();
  const waits = await ask(`And which colours are there, ${run}?`, false);
  daysAgo(waits, 5);
  const staff = await open('staff');
  const refused = await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
  await staff.goto(`${BASE}/en/admin/reports?target_type=question`, { waitUntil: 'networkidle' });
  await main(staff).getByText(QUESTION).first().waitFor();
  for (const lang of ['am', 'en']) {
    await staff.goto(`${BASE}/${lang}/admin/shops-to-call`, { waitUntil: 'networkidle' });
    await main(staff).locator('li').filter({ hasText: 'Merkato Mobile' }).filter({ hasText: words[lang].questions.toCall.split('{')[0].trim() }).first().waitFor();
    await checked(staff, `shops to call (${lang})`);
    await shot(staff, null, 'to-call', lang);
    await staff.goto(`${BASE}/${lang}/admin/questions`, { waitUntil: 'networkidle' });
    await main(staff).locator('[data-question]').filter({ hasText: QUESTION }).waitFor();
    expect(!(await main(staff).innerText()).includes(phone), 'staff read the number of whoever asked');
    await checked(staff, `questions, for staff (${lang})`);
    await shot(staff, null, 'staff', lang);
  }
  const desk = main(staff).locator('[data-question]').filter({ hasText: QUESTION });
  await desk.getByLabel(q.takeDownReason).fill('Demo: taken down for a moment.');
  await desk.getByRole('button', { name: q.takeDown }).tap();
  await desk.waitFor({ state: 'detached' });
  const gone = await visitor.request.get(`${BASE}/api/v1/catalog/products/${PRODUCT}/questions`, { headers: { 'Cache-Control': 'no-cache' } });
  expect(!(await gone.text()).includes(QUESTION), 'it still stands after it was taken down');
  await staff.goto(`${BASE}/en/admin/questions?which=taken_down`, { waitUntil: 'networkidle' });
  await desk.getByRole('button', { name: q.putBack }).tap();
  await desk.waitFor({ state: 'detached' });
  console.log('5 reported, taken down by staff and put back; a shop whose buyer waits for days stands in "Shops to call"');
  nothingElseWentWrong([['the buyer', 422], ['the buyer', 422], ['the buyer', 422], ['the shop', 422], ...Array.from({ length: refused }, () => ['staff', 401])]);
  console.log('ASK THE SHOP: ALL PASSED');
} finally {
  await browser.close();
}
