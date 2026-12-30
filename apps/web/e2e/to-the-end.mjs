// Ways that nobody had walked to their end (D-195), against a running API (8000) and web app (3000) filled
// by scripts/seed_demo.py (DEMO data), on a phone of 360 pixels:
//
//   node e2e/to-the-end.mjs [screenshot-folder]
//
// 1. A shop that writes only Amharic suggests two products. Staff take one and decline the other: the shop
//    reads both in its messages, with the reason, and comes to where it says its price.
// 2. The yearly check of a shop is due and it has sent a new paper: "Today" leads staff to it, and the
//    shop's own pages say what is true now.
// 3. The founder chooses other days on the page of exports and presses "Download" at once: the file is of
//    those days.
//
// English and Amharic, axe, 320 pixels, letters twice as large. What it changes it puts back at its end.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, expect, fits, letters, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const [shots] = process.argv.slice(2);
const LANGS = ['am', 'en'];
const words = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const RUN = `${randomInt(1e5, 1e6)}`;
const PHOTO = 'iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC';
const said = (text, values) => Object.entries(values).reduce((all, [name, value]) => all.replaceAll(`{${name}}`, value), text);

function run(args, input) {
  const done = spawnSync('uv', ['run', 'python', ...args], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8', input });
  expect(done.status === 0, `python: ${done.stderr.slice(-700)}`);
  return done.stdout.trim();
}
const python = (script, ...args) => run(['-c', `import sys
from sqlalchemy import text
from markx.core.db import session_scope
with session_scope() as db:
${script.trim().split('\n').map((line) => `    ${line}`).join('\n')}`, ...args]);
const work = () => run(['-m', 'markx.worker', '--once']);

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
  const shot = async (page, part, name, lang) => {
    if (!shots) return;
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await page.waitForTimeout(400);
      await part.first().evaluate((one) => one.scrollIntoView({ block: 'center' }));
      await page.waitForTimeout(150);
      await page.screenshot({ path: `${shots}/to-the-end-${name}-${device}-${lang}.png` });
    }
    await page.setViewportSize(PHONE.viewport);
  };

  const owner = await open('the owner');
  await owner.goto(`${BASE}/en/sign-in?next=/en/cart`, { waitUntil: 'networkidle' });
  await signIn(owner, SHOPS['piassa-electronics']);
  await owner.waitForURL(`${BASE}/en/cart`);
  const shop = python(`print(db.scalar(text("select seller_id from stores where slug = 'piassa-electronics'")))`);
  const staff = await open('the super administrator');
  const codes = await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET);

  // 1. Two suggestions in Amharic alone.
  const YES = `የሸክላ ጀበና ${RUN}`, NO = `የሸክላ ምጣድ ${RUN}`;
  const suggest = async (name) => {
    await owner.goto(`${BASE}/am/seller/${shop}/offers/propose?category=kitchen`, { waitUntil: 'networkidle' });
    const form = main(owner).locator('form').filter({ has: owner.locator('[name=name_am]') });
    await form.locator('[name=name_am]').fill(name);
    await form.locator('[name=name_en]').fill(name);
    await form.locator('[name=photos]').setInputFiles({ name: 'photo.png', mimeType: 'image/png', buffer: Buffer.from(PHOTO, 'base64') });
    await form.locator('button[type=submit]').tap();
    await owner.getByText(words.am.catalogue.proposed).waitFor();
    return python(`print(db.scalar(text("select product_id from product_translations where name = :n and language = 'am'"), {"n": sys.argv[1]}))`, name);
  };
  const yes = await suggest(YES), no = await suggest(NO);
  work();
  const decide = async (id, name, label, note) => {
    await staff.goto(`${BASE}/en/admin/catalog`, { waitUntil: 'networkidle' });
    const one = main(staff).locator('li').filter({ hasText: name });
    if (note) await one.locator('input[name=note]').fill(note);
    await Promise.all([
      staff.waitForResponse((answer) => answer.request().method() === 'POST' && answer.url().includes(id) && answer.ok()),
      one.getByRole('button', { name: label, exact: true }).tap(),
    ]);
  };
  await decide(yes, YES, words.en.admin.approveProduct);
  await decide(no, NO, words.en.admin.archiveProduct, 'The photo shows another thing.');
  undo.push(() => python(`db.execute(text("update products set status = 'archived' where id = :p"), {"p": sys.argv[1]})`, yes));
  for (const lang of LANGS) {
    const n = words[lang].notifications;
    await owner.goto(`${BASE}/${lang}/account?show=messages`, { waitUntil: 'networkidle' });
    await main(owner).getByText(said(n.seller_product_declined, { product: NO, note: ' The photo shows another thing.' })).waitFor();
    const taken = main(owner).getByRole('link').filter({ hasText: said(n.seller_product_added, { product: YES }) });
    await taken.waitFor();
    await checked(owner, `what became of a suggestion (${lang})`);
    await shot(owner, taken, 'messages', lang);
    await taken.tap();
    await owner.waitForURL(new RegExp(`/${lang}/seller/${shop}/offers/new\\?product=yesh`));
    await main(owner).getByText(YES).first().waitFor();
  }
  console.log('1 the shop reads what became of its two suggestions, and comes to where it says its price');

  // 2. The yearly check, and a paper that has run out.
  const [due, end] = python(`
row = db.execute(text("select s.recheck_due_on, d.id, d.expires_on from sellers s join seller_documents d on d.seller_id = s.id and d.review_status = 'accepted' where s.id = :s order by d.id limit 1"), {"s": sys.argv[1]}).one()
db.execute(text("update sellers set recheck_due_on = current_date - 9 where id = :s"), {"s": sys.argv[1]})
db.execute(text("update seller_documents set expires_on = current_date - 2 where id = :d"), {"d": row[1]})
print(row[0], f"{row[1]}|{row[2] or ''}")`, shop).split(' ');
  undo.push(() => python(`
db.execute(text("update sellers set recheck_due_on = :day where id = :s"), {"s": sys.argv[1], "day": sys.argv[2]})
document, day = sys.argv[3].split("|")
db.execute(text("update seller_documents set expires_on = cast(nullif(:day, '') as date) where id = :d"), {"d": document, "day": day})`, shop, due, end));
  for (const lang of LANGS) {
    const { seller, admin } = words[lang];
    await owner.goto(`${BASE}/${lang}/seller/${shop}`, { waitUntil: 'networkidle' });
    await main(owner).getByText(seller.recheckNow).waitFor();
    await shot(owner, main(owner).getByText(seller.recheckNow), 'check-shop', lang);
    await owner.goto(`${BASE}/${lang}/seller/${shop}/documents`, { waitUntil: 'networkidle' });
    await main(owner).getByText(seller.docRunOut, { exact: true }).waitFor();
    await checked(owner, `a paper that has run out (${lang})`);
    await shot(owner, main(owner).getByText(seller.docRunOut, { exact: true }), 'paper', lang);
    await staff.goto(`${BASE}/${lang}/admin`, { waitUntil: 'networkidle' });
    const waits = main(staff).locator('a[href$="/admin/sellers?show=check"]');
    await waits.first().waitFor();
    await shot(staff, waits, 'today', lang);
    await waits.first().tap();
    await staff.waitForURL(`${BASE}/${lang}/admin/sellers?show=check`);
    const row = main(staff).locator(`a[href="/${lang}/admin/sellers/${shop}"]`);
    await row.waitFor();
    expect(await main(staff).locator(`nav a[aria-current], [aria-current=page]`).filter({ hasText: admin.sellersToCheck }).count() > 0, 'the list does not say which one it is');
    await checked(staff, `shops to check again (${lang})`);
    await shot(staff, row, 'check-staff', lang);
  }
  await main(staff).locator(`a[href="/en/admin/sellers/${shop}"]`).tap();
  await main(staff).getByText(words.en.seller.docRunOut, { exact: true }).first().waitFor();
  console.log('2 a yearly check that is due stands on "Today", leads to the shop, and the shop reads what is true');

  // 3. Other days, and "Download" at once.
  for (const lang of LANGS) {
    await staff.goto(`${BASE}/${lang}/admin/exports`, { waitUntil: 'networkidle' });
    await main(staff).locator('[name=first_day]').fill('2026-02-03');
    await main(staff).locator('[name=last_day]').fill('2026-11-05');
    const [file] = await Promise.all([staff.waitForEvent('download'), main(staff).getByRole('button', { name: words[lang].admin.download, exact: true }).first().tap()]);
    expect(file.suggestedFilename() === 'markx-fees-2026-02-03-to-2026-11-05.csv', `the file is of other days: ${file.suggestedFilename()}`);
    await checked(staff, `exports (${lang})`);
    await shot(staff, main(staff).locator('#export-days'), 'exports', lang);
  }
  console.log('3 the file is of the days that stand in the fields');

  nothingElseWentWrong(Array(codes).fill(['the super administrator', 401]));
} finally {
  for (const back of undo.reverse()) await Promise.resolve(back()).catch((error) => console.error(String(error)));
  await browser.close();
}
console.log('to the end: everything as it should be');
