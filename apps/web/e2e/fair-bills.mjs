// A bill of an earlier shop comes first (D-131), on a 360-pixel phone with a
// touch screen, in a real browser against a running API (8000) and web app
// (3000) filled by scripts/seed_demo.py (DEMO data; the fake SMS sender):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/fair-bills.mjs [screenshot-folder]
//
// 1. Somebody whose shop is closed still has a MarkX bill to pay. The page
//    "Become a seller" says so, which bill it is and how to pay, and offers no
//    application; the closed shop's own page shows the bill as well. English
//    and Amharic.
// 2. MarkX records the payment: the same page opens the application. Another
//    bill comes while it is being written: the application's own page says which
//    one and how to pay it, in place of the button that sends it.
// 3. Somebody else applies with the same TIN. They are told nothing about it.
//    Staff see on the application the earlier shop, how it ended and what it
//    did not pay. English and Amharic.
// 4. They close the shop while the application waits (D-155): staff can neither approve nor
//    refuse it, so it is counted nowhere and stands on no list of those that wait, but among
//    the closed shops, still with the earlier one. English and Amharic.
//
// Each run makes two new people and two shops, and leaves them in the demo data.
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, fits, main, nothingElseWentWrong, PHONE, signIn, watch } from './phone.mjs';
import { unusedCode } from './staff-code.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
const [am, en] = ['am', 'en'].map((lang) => JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8')));
const digits = (count) => Array.from({ length: count }, () => randomInt(10)).join('');
const TIN = `9${digits(9)}`;
const NAME = `Selam Phones ${digits(4)} (DEMO)`;
const shot = (page, name) => (shots ? page.screenshot({ path: `${shots}/fair-bills-${name}.png`, fullPage: true }) : null);
/** On a phone and on a computer. */
const both = async (page, name, lang) => {
  if (!shots) return;
  await page.addStyleTag({ content: '.bottom-bar { position: static !important; }' });
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(200);
    await shot(page, `${name}-${device}-${lang}`);
  }
};

/** What no page does in a minute: a shop that was approved, sold, was billed
 * and closed; and, for staff, an application that was sent. */
function inTheRecords(script, ...args) {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys, uuid
from datetime import UTC, date, datetime, timedelta
from markx.billing.models import SellerBill
from markx.core.db import session_scope
from markx.payments import models as payments  # the bills point at the ledger
from markx.sellers.models import Seller
now = datetime.now(UTC)
with session_scope() as db:
    shop = db.get(Seller, uuid.UUID(sys.argv[1]))
${script.trim().split('\n').map((line) => `    ${line}`).join('\n')}`, ...args], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the demo data: ${done.stderr.slice(-500)}`);
}

const browser = await chromium.launch();
try {
  const person = async (who) => {
    const page = await (await browser.newContext(PHONE)).newPage();
    watch(page, who);
    await page.goto(`${BASE}/en/sign-in?next=/en/seller`);
    await signIn(page, `0915${digits(6)}`);
    await page.waitForURL(`${BASE}/en/seller`);
    return page;
  };
  const apply = async (page, name, tin = TIN) => {
    const made = await caller(page)('POST', '/api/v1/seller/applications', {
      kind: 'business', legal_name: 'Selam Trading PLC (DEMO)', trade_name: name, tin, licence_number: 'AA/14/2/000123/2018',
      contact_phone: '0911000001', shop_address: 'Bole Medhanialem, Alem Building, shop 12',
    });
    expect(made.status === 201, `an application: ${made.status} ${JSON.stringify(made.body)}`);
    return made.body.id;
  };

  // 1. The bill of a closed shop.
  const owner = await person('the owner of the closed shop');
  const shopId = await apply(owner, NAME);
  inTheRecords(`
shop.review_state, shop.status, shop.reviewed_at = "approved", "active", now
db.add(SellerBill(seller_id=shop.id, month=date(2026, 10, 1), status="sent", sales_santim=1850000, fees_santim=55500, reversals_santim=0, credit_santim=0, total_santim=55500, sent_at=now, due_at=now + timedelta(days=7)))`, shopId);
  const closed = await caller(owner)('POST', `/api/v1/seller/${shopId}/close`);
  expect(closed.status === 200, `closing the shop: ${closed.status} ${JSON.stringify(closed.body)}`);
  for (const [lang, title, month] of [['am', am.seller.owesTitle, null], ['en', 'First pay the MarkX bill of your earlier shop', 'October 2026']]) {
    await owner.goto(`${BASE}/${lang}/seller`, { waitUntil: 'networkidle' });
    await main(owner).getByRole('heading', { name: title }).waitFor();
    const owed = main(owner).locator('[data-owed-bills]');
    expect((await owed.innerText()).includes(NAME) && (await owed.innerText()).includes('555'), `the bill is not named (${lang}): ${await owed.innerText()}`);
    if (month) expect((await owed.innerText()).includes(month), 'the month of the bill is missing');
    expect(await main(owner).locator('form').count() === 0 && await main(owner).locator('input').count() === 0, `an application is offered while a bill is unpaid (${lang})`);
    await accessible(owner, `become a seller, an earlier bill first (${lang})`);
    await fits(owner, `become a seller, an earlier bill first (${lang})`);
    await shot(owner, `first-${lang}`);
    await owner.goto(`${BASE}/${lang}/seller/${shopId}`, { waitUntil: 'networkidle' });
    await main(owner).locator('[data-owed-bills]').waitFor();
    await accessible(owner, `a closed shop with a bill (${lang})`);
    await fits(owner, `a closed shop with a bill (${lang})`);
    await shot(owner, `closed-${lang}`);
    // Where to pay, the number, and "I have paid" stand behind the button (D-175).
    const { billPay: p } = lang === 'am' ? am : en;
    await main(owner).getByRole('link', { name: p.openOwed }).tap();
    await owner.waitForURL(`${BASE}/${lang}/seller/owed`);
    await main(owner).getByRole('heading', { name: p.owedTitle }).waitFor();
    const [number] = await main(owner).locator('[data-owed-bill]').evaluateAll((all) => all.map((one) => one.dataset.owedBill));
    expect((await main(owner).locator('[data-bill-number]').innerText()).includes(number), `the number of the bill does not stand there (${lang})`);
    // Said in Amharic, and corrected in English.
    await main(owner).getByRole('button', { name: lang === 'am' ? p.havePaid : p.correct, exact: true }).tap();
    await main(owner).getByLabel(p.reference).fill(`BFG7H2K1L${lang === 'am' ? 'M' : 'N'}`);
    await accessible(owner, `the bills to pay, "I have paid" (${lang})`);
    await fits(owner, `the bills to pay, "I have paid" (${lang})`);
    await main(owner).getByRole('button', { name: p.send }).tap();
    const said = main(owner).locator('[data-bill-said=looking]').getByText(`BFG7H2K1L${lang === 'am' ? 'M' : 'N'}`);
    await said.waitFor();
    await owner.waitForFunction((words) => document.activeElement?.textContent === words, p.sent);
    await accessible(owner, `the bills to pay, MarkX is looking (${lang})`);
    await both(owner, 'owed', lang);
    await owner.waitForLoadState('networkidle');
  }
  console.log('1 the bill of a closed shop comes first: which one, how to pay, no application; the closed shop shows it too; English and Amharic');

  // 2. Staff record the payment; then the application is open again.
  const staffContext = await browser.newContext({ viewport: { width: 1280, height: 860 } });
  const staff = await staffContext.newPage();
  watch(staff, 'staff');
  await staff.goto(`${BASE}/en/admin/sign-in`);
  await staff.fill('input[name=phone]', '0911000900');
  await staff.fill('input[name=password]', process.env.MARKX_DEMO_STAFF_PASSWORD || 'demo-only-staff-password-1');
  // A code already taken in this half minute is refused once (replay protection).
  let refusals = 0;
  for (;;) {
    await staff.fill('input[name=totp]', await unusedCode(TOTP));
    await staff.getByRole('button', { name: 'Sign in' }).click();
    if ((await Promise.race([staff.waitForURL(/\/en\/admin(?!\/sign-in)/).then(() => 'in'), staff.locator('form [role=alert]').waitFor().then(() => 'refused')])) === 'in') break;
    refusals += 1;
    expect(refusals < 3, 'the administrator cannot sign in');
    await staff.waitForTimeout(30_000 - (Date.now() % 30_000) + 1_000);
  }
  const { body: owes } = await caller(owner)('GET', '/api/v1/seller/owed');
  const paid = await caller(staff)('POST', `/api/v1/admin/bills/${owes.bills[0].id}/answer`, { claim_id: owes.bills[0].claim.id, found: 'all' });
  expect(paid.status === 200, `the payment: ${paid.status} ${JSON.stringify(paid.body)}`);
  await owner.goto(`${BASE}/en/seller`, { waitUntil: 'networkidle' });
  await main(owner).locator('form').first().waitFor();
  expect(await main(owner).locator('[data-owed-bills]').count() === 0, 'the paid bill still stands there');
  const begun = await apply(owner, `Selam Again ${digits(4)} (DEMO)`, `9${digits(9)}`);
  inTheRecords(`
db.add(SellerBill(seller_id=shop.id, month=date(2026, 11, 1), status="sent", sales_santim=700000, fees_santim=21000, reversals_santim=0, credit_santim=0, total_santim=21000, sent_at=now, due_at=now + timedelta(days=7)))`, shopId);
  for (const [lang, words] of [['am', am.seller.owesFirst], ['en', 'You can send this application as soon as the bill below is paid.']]) {
    await owner.goto(`${BASE}/${lang}/seller/${begun}`, { waitUntil: 'networkidle' });
    await main(owner).getByText(words).waitFor();
    expect((await main(owner).locator('[data-owed-bills]').innerText()).includes('210') && await main(owner).getByRole('button', { name: 'Send my application' }).count() === 0, `the application can be sent while a bill is unpaid, or does not say which (${lang})`);
    await accessible(owner, `an application, and then a bill (${lang})`);
    await fits(owner, `an application, and then a bill (${lang})`);
    await shot(owner, `begun-${lang}`);
  }
  console.log('2 once MarkX has recorded the payment, the application is open; a bill that comes while it is written stands on its page, in place of the button');

  // 3. The same TIN, another person.
  const other = await person('somebody else with the same TIN');
  const secondId = await apply(other, `New Hope ${digits(4)} (DEMO)`);
  await other.goto(`${BASE}/en/seller/${secondId}`, { waitUntil: 'networkidle' });
  const told = await main(other).innerText();
  expect(!told.includes(NAME) && !/earlier|unpaid/i.test(told), `the applicant is told about somebody else's shop: ${told}`);
  inTheRecords('shop.review_state, shop.submitted_at = "pending", now', secondId);
  for (const [lang, title, same, unpaid] of [['am', am.admin.earlierTitle, null, null], ['en', 'Other shops of this person and this TIN', 'The same TIN, another person.', 'Unpaid bill for November 2026: ETB 210']]) {
    await staff.goto(`${BASE}/${lang}/admin/sellers/${secondId}`, { waitUntil: 'networkidle' });
    const part = staff.locator('[data-earlier-shops="1"]');
    await part.getByRole('heading', { name: title }).waitFor();
    const words = await part.innerText();
    expect(words.includes(NAME) && (!same || (words.includes(same) && words.includes(unpaid) && /Closed by its owner on \d/.test(words))), `what staff read (${lang}): ${words}`);
    await accessible(staff, `an application with an earlier shop (${lang})`);
    await shot(staff, `staff-${lang}`);
  }
  console.log('3 somebody else with the same TIN is told nothing; staff see the earlier shop, how it ended and its unpaid bill; English and Amharic');

  // 4. Closed while it waited.
  const waiting = async () => (await caller(staff)('GET', '/api/v1/admin/today')).body.waiting.find((one) => one.key === 'applications')?.count ?? 0;
  const before = await waiting();
  const [name] = (await staff.locator('h1').innerText()).split('\n');
  expect((await caller(other)('POST', `/api/v1/seller/${secondId}/close`)).status === 200, 'closing a shop whose application waits');
  expect(before >= 1 && await waiting() === before - 1, `counted ${before} before and ${await waiting()} after it was closed`);
  for (const [lang, words] of [['am', am], ['en', en]]) {
    const a = words.admin;
    await staff.goto(`${BASE}/${lang}/admin/sellers`, { waitUntil: 'networkidle' });
    expect(await main(staff).getByText(name).count() === 0, `a closed shop stands among those that wait (${lang})`);
    await main(staff).getByRole('link', { name: a.sellersClosed }).click();
    await staff.waitForURL(`${BASE}/${lang}/admin/sellers?show=closed`);
    const row = main(staff).getByRole('listitem').filter({ hasText: name });
    await row.getByText(a.closedUndecided).waitFor();
    await accessible(staff, `the closed shops (${lang})`);
    await fits(staff, `the closed shops (${lang})`);
    await both(staff, 'closed-shops', lang);
    await row.getByRole('link').click();
    await staff.waitForURL(`${BASE}/${lang}/admin/sellers/${secondId}`);
    await staff.locator('[data-earlier-shops="1"]').waitFor();
    expect(await main(staff).getByRole('button', { name: a.rejectApplication }).count() === 0, `a decision is offered that MarkX refuses (${lang})`);
    await accessible(staff, `a shop that was closed before MarkX decided (${lang})`);
    await both(staff, 'closed-shop', lang);
  }
  console.log('4 closed while its application waited: no longer counted or on the list, found among the closed shops with the earlier one; English and Amharic');
  nothingElseWentWrong(Array.from({ length: refusals }, () => ['staff', 401]));
  console.log('fair bills: all steps passed');
} finally {
  await browser.close();
}
