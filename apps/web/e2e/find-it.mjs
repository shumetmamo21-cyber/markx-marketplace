// A buyer finds it, in any words (D-169), in a real browser against a running API (8000) and web app
// (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/find-it.mjs [screenshot-folder]
//
// 1. A visitor on a phone types Amharic, in both letters, and finds what a shop named in English.
// 2. A brand that nobody sells: the goods are there, the page says what is missing, and one asks for it
//    with the words filled in.
// 3. A search without a result and a category without goods lead on: to goods that are near, to
//    "Can't find it?", and for a shop to its form, with the name filled in.
// 4. The home page repeats no product while there are few, and categories with goods come first.
// 5. Staff look a word up, add one, and it is found at once; they switch it off and take it back.
//
// English and Amharic, axe on every page, 320 pixels, letters twice as large.
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';

import { accessible, BASE, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const STORE = 'bole-phone-house';
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));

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
  const shot = async (page, name, lang) => {
    if (!shots) return;
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      // Pictures load when they come into sight.
      await page.evaluate(async () => { for (let at = 0; at < document.body.scrollHeight; at += 400) { scrollTo(0, at); await new Promise((next) => { setTimeout(next, 60); }); } scrollTo(0, 0); });
      await page.waitForTimeout(300);
      await page.screenshot({ path: `${shots}/find-it-${name}-${device}-${lang}.png`, fullPage: true });
    }
  };
  const names = (page) => main(page).locator('h2, h3').allInnerTexts();

  // 1. Any words, both letters.
  const buyer = await open('a visitor');
  for (const typed of ['ስልክ', 'ስልኮች', 'yesilk', 'mobile phone', 'ሳምሱንግ ስልክ', 'samsng']) {
    await buyer.goto(`${BASE}/en/search?q=${encodeURIComponent(typed)}`);
    const heading = await main(buyer).getByRole('heading', { level: 1 }).innerText();
    expect(!heading.startsWith('Nothing'), `${typed} finds a phone: ${heading}`);
    expect((await main(buyer).innerText()).includes('Samsung'), `${typed} finds the Samsung`);
  }
  for (const lang of ['en', 'am']) {
    await buyer.goto(`${BASE}/${lang}/search?q=${encodeURIComponent('ስልክ')}`);
    await checked(buyer, `a search in the other language, ${lang}`);
    await shot(buyer, 'found', lang);
  }
  console.log('ok  Amharic in both letters finds what was named in English');

  // 2. and 3. No dead ends.
  for (const lang of ['en', 'am']) {
    const s = words[lang].search;
    await buyer.goto(`${BASE}/${lang}/search?q=${encodeURIComponent('zorbex phone')}`);
    await main(buyer).getByText(s.without.replace('{words}', 'zorbex')).waitFor();
    expect(await main(buyer).getByLabel(s.requestWords).inputValue() === 'zorbex phone', 'the words are filled in');
    await checked(buyer, `a brand that nobody sells, ${lang}`);
    await shot(buyer, 'missing-brand', lang);
    await buyer.goto(`${BASE}/${lang}/search?q=${encodeURIComponent(lang === 'en' ? 'washing machine' : 'ልብስ ማጠቢያ ማሽን')}`);
    await main(buyer).getByRole('heading', { name: s.requestTitle }).waitFor();
    await checked(buyer, `a search without a result, ${lang}`);
    await shot(buyer, 'nothing', lang);
    await buyer.goto(`${BASE}/${lang}/c/shoes`);
    await main(buyer).getByRole('heading', { name: s.elsewhere }).waitFor();
    await main(buyer).getByRole('link', { name: s.sellHere }).waitFor();
    await checked(buyer, `a category without goods, ${lang}`);
    await shot(buyer, 'empty-category', lang);
  }
  await buyer.goto(`${BASE}/en/search?q=${encodeURIComponent('washing machine')}`);
  await main(buyer).getByLabel(words.en.search.requestWords).fill('A small washing machine');
  await main(buyer).getByRole('button', { name: words.en.search.requestSend }).tap();
  await main(buyer).getByText(words.en.search.requestSent).waitFor();
  console.log('ok  a search without a result leads on: near goods, asking for it, and the words can be changed');

  // A shop comes to its form with the name filled in, also when it has to sign in first.
  await main(buyer).getByRole('link', { name: words.en.search.sellHere }).tap();
  await buyer.waitForURL(/sign-in\?next=/);
  await signIn(buyer, SHOPS[STORE]);
  await buyer.waitForURL(/\/listings\/new\?sell=/);
  await buyer.waitForFunction(() => [...document.querySelectorAll('input')].some((one) => one.value === 'washing machine'));
  console.log('ok  "Sell it here" opens the form of the shop, after signing in, with the name');

  // 4. The home page and the categories.
  const visitor = await open('another visitor');
  for (const lang of ['en', 'am']) {
    await visitor.goto(`${BASE}/${lang}`);
    const links = await main(visitor).locator('a[href*="/p/"]').evaluateAll((all) => all.map((one) => new URL(one.href).pathname));
    const shown = links.filter((one, at) => links.indexOf(one) === at);
    expect(shown.length > 0, 'the home page has goods');
    const answer = (await caller(visitor)('GET', `/api/v1/search/shelves?lang=${lang}&once=true`)).body;
    const rows = [answer.popular, answer.newest, answer.best_prices].flat().map((one) => one.slug);
    if (rows.length < 36) expect(new Set(rows).size === rows.length, `no product twice on the home page: ${rows}`);
    await checked(visitor, `the home page, ${lang}`);
    await shot(visitor, 'home', lang);
    await visitor.goto(`${BASE}/${lang}/categories`);
    const first = await main(visitor).locator('li a[href*="/c/"]').first().getAttribute('href');
    expect(first.endsWith('/c/electronics'), `the category with goods comes first: ${first}`);
    await checked(visitor, `the categories, ${lang}`);
    await shot(visitor, 'categories', lang);
  }
  console.log(`ok  the home page repeats nothing, and categories with goods come first (${(await names(visitor)).length} headings)`);

  // 5. The list belongs to staff.
  const staff = await open('staff');
  await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);
  await staff.goto(`${BASE}/en/admin/search`);
  const a = words.en.admin;
  await staff.getByLabel(a.wordsFind).fill('charger');
  await staff.getByRole('button', { name: a.wordsFind }).tap();
  await staff.waitForURL(/q=charger/);
  await main(staff).locator('summary', { hasText: 'ቻርጀር' }).first().tap();
  await main(staff).getByLabel(a.wordsLatin).first().waitFor();
  for (const lang of ['en', 'am']) {
    await staff.goto(`${BASE}/${lang}/admin/search?q=charger`);
    await main(staff).locator('summary', { hasText: 'ቻርጀር' }).first().tap();
    await checked(staff, `the words of the search, ${lang}`);
    await shot(staff, 'words', lang);
  }
  // A word that nobody knows finds nothing, and right after it was added it finds the phone.
  const finds = async (typed) => (await caller(visitor)('GET', `/api/v1/search?q=${encodeURIComponent(typed)}`)).body.total;
  expect(await finds('ቀልብሴ') === 0, 'nobody knows this word yet');
  await staff.goto(`${BASE}/en/admin/search?q=phone`);
  const phone = main(staff).locator('li', { has: staff.locator('summary', { hasText: 'ስማርት ስልክ' }) }).first();
  await phone.locator('summary').tap();
  const before = await phone.getByLabel(a.wordsAmharic).inputValue();
  await phone.getByLabel(a.wordsAmharic).fill(`${before}, ቀልብሴ`);
  await phone.getByRole('button', { name: a.wordsSave }).tap();
  await main(staff).getByText(a.wordsByStaff, { exact: true }).first().waitFor();
  expect(await finds('ቀልብሴ') > 0, 'the new word finds the phones at once');
  await staff.goto(`${BASE}/en/admin/search?only=staff`);
  const written = main(staff).locator('li', { has: staff.locator('summary', { hasText: 'ስልክ' }) }).first();
  await written.locator('summary').tap();
  await written.getByRole('button', { name: a.wordsBack }).tap();
  await main(staff).getByText(a.wordsNone).waitFor();
  expect(await finds('ቀልብሴ') === 0, 'taken back, it is as before');
  console.log('ok  staff see the words, add one that is found at once, and take it back');

  nothingElseWentWrong([]);
  console.log('all steps passed');
} finally {
  await browser.close();
}
