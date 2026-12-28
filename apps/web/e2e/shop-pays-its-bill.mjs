// A shop pays its bill (D-175), on a 360-pixel phone with a touch screen, in a real browser against a
// running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/shop-pays-its-bill.mjs [screenshot-folder]
//
// 1. A draft that asks for money cannot be sent while nobody has written where shops pay MarkX: its
//    page says why and leads to that setting. Once it is written there, the bill goes out.
// 2. The shop reads how much, until when, where to pay and the number to write beside the payment. It
//    presses "I have paid"; what is no amount is said on the page. It corrects what it said.
// 3. Staff see it first in their list, with the number, the amount and the reference, and answer: a
//    part is here. The shop reads what is left, says the rest, and staff find nothing, with a word.
//    It says it once more, and all of it is there.
// 4. It was paid once more: it waits for the next bill, off which it comes, and both sides see it.
//    A payment that nobody announced is written down.
//
// Everything in English and in Amharic, with the accessibility check. Each run leaves two paid bills.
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
const WORDS = Object.fromEntries(['am', 'en'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const { en } = WORDS;
const SHOP = 'merkato-mobile';
const WHERE = 'telebirr 0911 000 000\nMarkX (DEMO)';
// Two months of long ago that no other journey bills.
const YEAR = Number(process.env.MARKX_JOURNEY_YEAR) || 2000 + randomInt(20);
const MONTHS = [`${YEAR}-10-01`, `${YEAR}-11-01`];

/** On a phone and on a computer. */
const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.addStyleTag({ content: '.bottom-bar { position: static !important; }' });
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(200);
    await page.screenshot({ path: `${shots}/shop-pays-${name}-${device}-${lang}.png`, fullPage: true });
  }
};
const settled = (page) => page.waitForLoadState('networkidle');

/** Two drafts of the demo shop, as the worker makes them at the end of a month. */
function drafts() {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys, json
from datetime import date
from sqlalchemy import select
from markx.billing.models import SellerBill
from markx.core.db import session_scope
from markx.payments import models as payments  # the bills point at the ledger
from markx.sellers.models import Store
with session_scope() as db:
    shop = db.scalar(select(Store.seller_id).where(Store.slug == "${SHOP}"))
    made = []
    for month in sys.argv[1:]:
        bill = SellerBill(seller_id=shop, month=date.fromisoformat(month), sales_santim=4_000_000, fees_santim=120_000, reversals_santim=0, credit_santim=0, total_santim=120_000)
        db.add(bill)
        db.flush()
        made.append({"id": str(bill.id), "number": bill.number})
    print(json.dumps({"shop": str(shop), "bills": made}))`, ...MONTHS], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the demo data: ${done.stderr.slice(-500)}`);
  return JSON.parse(done.stdout.trim().split('\n').at(-1));
}

const browser = await chromium.launch();
try {
  const { shop, bills: [first, second] } = drafts();
  const staff = await (await browser.newContext(PHONE)).newPage();
  watch(staff, 'staff');
  await staff.goto(`${BASE}/en/admin/sign-in`);
  await staff.fill('input[name=phone]', '0911000900');
  await staff.fill('input[name=password]', process.env.MARKX_DEMO_STAFF_PASSWORD || 'demo-only-staff-password-1');
  await staff.fill('input[name=totp]', await unusedCode(TOTP));
  await staff.getByRole('button', { name: 'Sign in' }).tap();
  await staff.waitForURL(/\/en\/admin(?!\/sign-in)/);
  const setting = '/api/v1/admin/settings/billing.markx_payment_details';
  const { body: settings } = await caller(staff)('GET', '/api/v1/admin/settings');
  const before = settings.find((one) => one.key === 'billing.markx_payment_details').value;
  await caller(staff)('PUT', setting, { value: '' });
  // What a journey that stopped in the middle left unpaid: what is too much would come off it.
  for (const left of (await caller(staff)('GET', '/api/v1/admin/bills?status=sent')).body.bills.filter((one) => one.seller_id === shop && one.total_santim > 0)) {
    const [path, body] = left.claim ? ['answer', { claim_id: left.claim.id, found: 'nothing', words: 'Left over (DEMO).' }] : ['paid', { method: 'telebirr' }];
    await caller(staff)('POST', `/api/v1/admin/bills/${left.id}/${path}`, body);
    if (left.claim) await caller(staff)('POST', `/api/v1/admin/bills/${left.id}/paid`, { method: 'telebirr' });
  }

  // 1. Nowhere to pay: not sent.
  const at = (page, lang, path) => page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
  for (const lang of ['am', 'en']) {
    const a = WORDS[lang].admin;
    await at(staff, lang, `/admin/bills/${first.id}`);
    await main(staff).getByText(a.billNowhere).waitFor();
    expect(await main(staff).getByRole('button', { name: a.billSend }).count() === 0, `a bill that asks for money can be sent although nobody knows where to pay (${lang})`);
    await accessible(staff, `a draft, and nowhere to pay (${lang})`);
    await fits(staff, `a draft, and nowhere to pay (${lang})`);
    await shot(staff, 'nowhere', lang);
  }
  await main(staff).getByRole('link', { name: en.admin.billNowhereLink }).tap();
  await staff.waitForURL(/\/en\/admin\/settings#billing\.markx_payment_details$/);
  const row = staff.locator('[id="billing.markx_payment_details"]');
  await row.locator('textarea, input').first().fill(WHERE.replace('\n', ', '));
  await row.getByRole('button').first().tap();
  await row.getByText(en.admin.done).waitFor();
  await at(staff, 'en', `/admin/bills/${first.id}`);
  await main(staff).getByRole('button', { name: en.admin.billSend }).tap();
  await main(staff).getByText(en.seller.billStage_due).waitFor();
  console.log('1 a bill that asks for money goes out only once it is written where shops pay MarkX; its page leads there; English and Amharic');

  // 2. The shop reads it, and says that it has paid.
  const owner = await (await browser.newContext(PHONE)).newPage();
  watch(owner, 'the shop');
  await owner.goto(`${BASE}/en/sign-in?next=/en/seller`);
  await signIn(owner, '0911000901');
  await owner.waitForURL((url) => url.pathname.startsWith('/en/seller'));
  const bill = `/seller/${shop}/bills/${first.id}`;
  for (const lang of ['am', 'en']) {
    const { billPay: p, seller: s } = WORDS[lang];
    await at(owner, lang, bill);
    const words = await main(owner).innerText();
    for (const part of [p.numberTitle, first.number, 'MarkX (DEMO)', s.howToPayTitle]) expect(words.includes(part), `the bill does not say "${part}" (${lang}): ${words}`);
    await main(owner).getByRole('button', { name: p.havePaid, exact: true }).waitFor();
    await accessible(owner, `a bill to pay (${lang})`);
    await fits(owner, `a bill to pay (${lang})`);
    await shot(owner, 'to-pay', lang);
    await main(owner).getByRole('button', { name: p.havePaid, exact: true }).tap();
    await main(owner).getByLabel(p.amount).waitFor();
    await accessible(owner, `"I have paid", the form (${lang})`);
    await fits(owner, `"I have paid", the form (${lang})`);
    await shot(owner, 'form', lang);
  }
  const p = en.billPay;
  const say = async (amount, reference, button = p.havePaid) => {
    const form = main(owner).locator('[data-say-paid] form');
    if (!(await form.count())) await main(owner).getByRole('button', { name: button, exact: true }).tap();
    await form.getByLabel(p.amount).fill(amount);
    await form.getByLabel(p.reference).fill(reference);
    await form.getByRole('button', { name: p.send }).tap();
  };
  await say('twelve', 'BFG7H2K1LM');
  await main(owner).getByText(p.badAmount).waitFor();
  await say('1,200', 'bfg7h2k1lx');
  await main(owner).locator('[data-bill-said=looking]').waitFor();
  // It was the bank, not telebirr's number: corrected before anybody has looked.
  await settled(owner);
  await main(owner).getByRole('button', { name: p.correct }).tap();
  await main(owner).getByLabel(p.method).selectOption('bank_transfer');
  await say('1200.00', 'FT26012ABCD');
  await main(owner).locator('[data-bill-said=looking]').getByText('FT26012ABCD').waitFor();
  for (const lang of ['am', 'en']) {
    const { billPay: q } = WORDS[lang];
    await at(owner, lang, bill);
    const said = await main(owner).locator('[data-bill-said=looking]').innerText();
    expect(said.includes(q.looking) && said.includes(q.holds) && said.includes('1,200') && said.includes('FT26012ABCD'), `what the bill says while MarkX looks (${lang}): ${said}`);
    await accessible(owner, `MarkX is looking (${lang})`);
    await fits(owner, `MarkX is looking (${lang})`);
    await shot(owner, 'looking', lang);
  }
  console.log('2 the shop reads how much, until when, where and with which number; "I have paid" is said, checked and corrected; the bill says that MarkX is looking; English and Amharic');

  // 3. Staff look.
  for (const lang of ['am', 'en']) {
    const { admin: a, today } = WORDS[lang];
    await at(staff, lang, '/admin');
    await main(staff).getByText(today.list_bill_claims).first().waitFor();
    await shot(staff, 'staff-today', lang);
    await at(staff, lang, '/admin/bills');
    const [top] = await main(staff).getByRole('listitem').allInnerTexts();
    for (const part of ['Merkato Mobile', first.number, '1,200', 'FT26012ABCD', a.billClaimTitle]) expect(top.includes(part), `the first bill in the list does not say "${part}" (${lang}): ${top}`);
    await accessible(staff, `the bills, one said to be paid (${lang})`);
    await fits(staff, `the bills, one said to be paid (${lang})`);
    await shot(staff, 'staff-list', lang);
    await at(staff, lang, `/admin/bills/${first.id}`);
    await main(staff).getByRole('button', { name: a.billAll.replace('{amount}', '').trim() }).waitFor();
    await main(staff).getByRole('button', { name: a.billNothing }).tap();
    await main(staff).getByLabel(a.billNothingWords).waitFor();
    await accessible(staff, `a payment to look for (${lang})`);
    await fits(staff, `a payment to look for (${lang})`);
    await shot(staff, 'staff-answers', lang);
  }
  const a = en.admin;
  const answer = async (open, label, value) => {
    await at(staff, 'en', `/admin/bills/${first.id}`);
    await main(staff).getByRole('button', { name: open }).tap();
    await main(staff).getByLabel(label).fill(value);
    await main(staff).locator('form').getByRole('button', { name: open }).tap();
    await main(staff).locator('[data-bill-claim]').waitFor({ state: 'detached' });
    // Said where the forms were, and the keyboard stands there.
    await staff.waitForFunction((words) => document.activeElement?.textContent === words, a.billAnswered);
  };
  await answer(a.billPart, a.billPartAmount, '500');
  for (const lang of ['am', 'en']) {
    const { billPay: q } = WORDS[lang];
    await at(owner, lang, bill);
    const words = await main(owner).innerText();
    expect(words.includes(q.left.split('{')[0].trim()) && words.includes('700') && words.includes('500') && words.includes(q.paymentsTitle), `a part came (${lang}): ${words}`);
    await accessible(owner, `a part came (${lang})`);
    await fits(owner, `a part came (${lang})`);
    await shot(owner, 'part', lang);
  }
  await main(owner).getByRole('button', { name: p.havePaid, exact: true }).tap();
  expect(await main(owner).getByLabel(p.amount).inputValue() === '700', 'the form does not begin with what is left');
  // Another page of the same bill, opened before this word: it says nothing over it.
  const older = await owner.context().newPage();
  watch(older, 'the shop, a page from before');
  await at(older, 'en', bill);
  await say('700', 'BFG7H2K1LN');
  await main(owner).locator('[data-bill-said=looking]').waitFor();
  const late = main(older).locator('[data-say-paid] form');
  await main(older).getByRole('button', { name: p.havePaid, exact: true }).tap();
  await late.getByLabel(p.reference).fill('BFG7H2K1LQ');
  await late.getByRole('button', { name: p.send }).tap();
  await main(older).getByText(en.apiErrors.bill_said_changed).waitFor();
  await main(older).locator('[data-bill-said=looking]').getByText('BFG7H2K1LN').waitFor();
  await older.close();
  await answer(a.billNothing, a.billNothingWords, 'No BFG7H2K1LN in our telebirr. Is it an M at the end?');
  for (const lang of ['am', 'en']) {
    const { billPay: q } = WORDS[lang];
    await at(owner, lang, bill);
    const words = await main(owner).locator('[data-bill-said=nothing]').innerText();
    expect(words.includes(q.nothingTitle) && words.includes('Is it an M at the end?') && words.includes('BFG7H2K1LN'), `nothing came (${lang}): ${words}`);
    await accessible(owner, `nothing came (${lang})`);
    await fits(owner, `nothing came (${lang})`);
    await shot(owner, 'nothing', lang);
  }
  await say('700', 'BFG7H2K1LM');
  await main(owner).locator('[data-bill-said=looking]').waitFor();
  await at(staff, 'en', `/admin/bills/${first.id}`);
  await main(staff).getByRole('button', { name: 'All of it is here: ETB 700' }).tap();
  await main(staff).locator('[data-bill-claim]').waitFor({ state: 'detached' });
  await at(owner, 'en', bill);
  await main(owner).getByText(en.seller.billStage_paid, { exact: true }).waitFor();
  console.log('3 staff see it first and answer a part, nothing with a word, and all; the shop reads each; English and Amharic');

  // 4. Once more, and off the next bill.
  // The same reference as before: staff are warned, and nothing came. It stands on the paid bill too.
  await say('300', 'BFG7H2K1LM', p.again);
  await main(owner).locator('[data-bill-said=looking]').waitFor();
  for (const lang of ['am', 'en']) {
    await at(staff, lang, `/admin/bills/${first.id}`);
    const warned = await main(staff).locator('[data-reference-counted]').innerText();
    expect(warned.includes(WORDS[lang].admin.billReferenceCounted) && warned.includes(first.number), `staff are not warned of a reference that is counted already (${lang}): ${warned}`);
    await accessible(staff, `a reference that is counted already (${lang})`);
    await fits(staff, `a reference that is counted already (${lang})`);
    await shot(staff, 'staff-same-reference', lang);
  }
  await answer(a.billNothing, a.billNothingWords, 'That is the payment of before.');
  await at(owner, 'en', bill);
  await main(owner).locator('[data-bill-said=nothing]').getByText(p.nothingPaid).waitFor();
  await say('300', 'BFG7H2K1LZ', p.again);
  await main(owner).locator('[data-bill-said=looking]').waitFor();
  await at(staff, 'en', `/admin/bills/${first.id}`);
  await main(staff).getByRole('button', { name: 'All of it is here: ETB 300' }).tap();
  await main(staff).locator('[data-bill-claim]').waitFor({ state: 'detached' });
  for (const lang of ['am', 'en']) {
    await at(owner, lang, bill);
    const came = await main(owner).locator('[data-bill-payments]').innerText();
    expect(came.includes(WORDS[lang].billPay.overWaits.split('{amount}')[1].trim()), `what was too much is not said (${lang}): ${came}`);
    await accessible(owner, `paid once more (${lang})`);
    await shot(owner, 'too-much', lang);
    await at(staff, lang, `/admin/bills/${second.id}`);
    expect((await main(staff).innerText()).includes(WORDS[lang].admin.billComesOff.split('{amount}')[1].trim()), `the draft does not say what comes off it (${lang})`);
  }
  await main(staff).getByRole('button', { name: a.billSend }).tap();
  await main(staff).getByText('Left to pay: ETB 900').waitFor();
  for (const lang of ['am', 'en']) {
    await at(owner, lang, `/seller/${shop}/bills`);
    const words = await main(owner).innerText();
    for (const part of [first.number, second.number, '900', 'FT26012ABCD', 'BFG7H2K1LZ']) expect(words.includes(part), `"Fees and bills" does not say "${part}" (${lang}): ${words}`);
    await accessible(owner, `fees and bills (${lang})`);
    await fits(owner, `fees and bills (${lang})`);
    await shot(owner, 'bills', lang);
  }
  // Found by the number that stood beside the money, and written down.
  for (const lang of ['am', 'en']) {
    await at(staff, lang, `/admin/bills?number=${second.number}`);
    expect(await main(staff).getByRole('listitem').count() === 1, `the bill is not found by its number (${lang})`);
    await main(staff).getByRole('listitem').getByRole('link').tap();
    await staff.waitForURL(`${BASE}/${lang}/admin/bills/${second.id}`);
    await main(staff).getByLabel(WORDS[lang].admin.billAmount).waitFor();
    await accessible(staff, `a payment that nobody announced (${lang})`);
    await fits(staff, `a payment that nobody announced (${lang})`);
    await shot(staff, 'staff-writes-down', lang);
  }
  await main(staff).getByRole('button', { name: a.billWriteDown }).tap();
  await main(staff).getByText(en.seller.billStage_paid, { exact: true }).waitFor();
  for (const lang of ['am', 'en']) {
    await at(staff, lang, '/admin/exports');
    await main(staff).getByText(WORDS[lang].admin.exportBillPayments).waitFor();
    await accessible(staff, `the files for an accountant (${lang})`);
    await fits(staff, `the files for an accountant (${lang})`);
    await shot(staff, 'exports', lang);
  }
  await caller(staff)('PUT', setting, { value: before });
  console.log('4 what was paid too much comes off the next bill, and both sides see it; a payment that nobody announced is found by the number and written down; English and Amharic');
  // The one refusal it asked for: the page from before.
  nothingElseWentWrong([['the shop, a page from before', 409]]);
  console.log('a shop pays its bill: all steps passed');
} finally {
  await browser.close();
}
