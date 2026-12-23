// Taking a Telegram account off for good (F-24, D-135), on a 360-pixel phone with
// a touch screen, in a real browser against a running API (8000) and web app
// (3000) filled by scripts/seed_demo.py (DEMO data). The API needs the test-only
// values of the journeys `telegram-connection` and `email-links` together, and so
// does this one. It plays Telegram (it calls the webhook as Telegram would) and
// the mail server; nothing leaves this machine:
//
//   MARKX_TELEGRAM_WEBHOOK_SECRET=… MARKX_TELEGRAM_BOT_USERNAME=… MARKX_EMAIL_…=… \
//   MARKX_DEMO_TOTP_SECRET=… node e2e/telegram-off.mjs [screenshot-folder]
//
// 1. An owner with a confirmed address and a Telegram account that is not theirs:
//    a wrong password changes nothing; the right one stops that Telegram account
//    at once, and the page says until when it can be called back. While the address
//    is new it cannot be asked.
// 2. The link in the email keeps everything as it was, once somebody presses the
//    button, and says to choose a new password.
// 3. Asked again, and seven days later (the journey lets them pass in the
//    database) it is final: the account has no Telegram and no number.
// 4. Without a confirmed address: the page says to call MarkX, and the request can
//    be taken back; staff check an
//    order with the person, another member of staff has to approve, and staff can
//    keep the Telegram account.
//
// English and Amharic, axe, on a phone's and on a desktop's screen.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { playMailServer } from './mail.mjs';
import { accessible, BASE, caller, expect, findOffers, inBothLanguages, main, nothingElseWentWrong, PHONE, signInStaff, watch } from './phone.mjs';
import { codeOf } from './telegram-code.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const API = process.env.MARKX_API_ORIGIN || 'http://127.0.0.1:8000';
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
const SECRET = process.env.MARKX_TELEGRAM_WEBHOOK_SECRET;
expect(TOTP && SECRET, 'set MARKX_DEMO_TOTP_SECRET and MARKX_TELEGRAM_WEBHOOK_SECRET to the test-only values');
const RUN = `${randomInt(1e7, 1e8)}`;
const PASSWORD = 'a made-up journey password';
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const w = words.en.telegramOff;
const button = (part, name) => part.getByRole('button', { name, exact: true });
const SECURITY = '/account?show=security';
const off = (page) => main(page).locator('[data-telegram-off]');

let updateId = randomInt(1_000_000_000);
/** Telegram delivers a message of this Telegram account to the bot. */
async function telegramSends(from, message) {
  const update = { update_id: ++updateId, message: { message_id: 1, date: Math.floor(Date.now() / 1000), from: { id: from, is_bot: false, first_name: 'Journey' }, chat: { id: from, type: 'private' }, ...message } };
  const answer = await fetch(`${API}/api/v1/telegram/webhook`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': SECRET }, body: JSON.stringify(update) });
  expect(answer.status === 200, `the webhook answered ${answer.status}`);
  return answer.json();
}
/** What no page can do: days pass, in the database. */
function later(userId, ...statements) {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys
from sqlalchemy import text
from markx.core.db import session_scope
with session_scope() as db:
    for one in sys.argv[2:]:
        db.execute(text(one), {"u": sys.argv[1]} if ":u" in one else {})`, userId, ...statements], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, done.stderr.slice(-600));
}
const aWeekPasses = (userId) => later(userId,
  "update telegram_removals set started_at = started_at - interval '8 days', cuts_at = cuts_at - interval '8 days' where user_id = :u and status = 'waiting'",
  "update scheduled_jobs set next_run_at = now() where name = 'accounts.cut_telegram'");
/** The address and the password are not new any more. */
const settlesIn = (userId) => later(userId,
  "update users set password_changed_at = password_changed_at - interval '8 days', email_confirmed_at = email_confirmed_at - interval '8 days' where id = :u");

const mail = await playMailServer();
const browser = await chromium.launch();
try {
  const open = async (who) => {
    const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
    watch(page, who);
    return page;
  };
  const done = async (answer, what) => {
    const { status, body } = await answer;
    expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
    return body;
  };
  /** A new account with an email address, and a Telegram account connected to it. */
  const owner = async (who, telegramId) => {
    const page = await open(who);
    await page.goto(`${BASE}/en`);
    const call = caller(page);
    const email = `${who.replace(/\W/g, '')}.${RUN}@example.com`;
    const { me } = await done(call('POST', '/api/v1/auth/email/register', { name: 'Sara (DEMO)', email, password: PASSWORD, language: 'en' }), 'the account');
    const asked = await done(call('POST', '/api/v1/me/telegram/link'), 'a link');
    const shown = await telegramSends(telegramId, { text: `/start ${asked.link.split('start=')[1]}` });
    await done(call('POST', '/api/v1/me/telegram/code', { code: codeOf(shown) }), 'the code');
    return { page, call, id: me.id, email };
  };
  const type = async (page, password) => {
    await off(page).locator('summary').tap();
    await off(page).locator('input[name=password]').fill(password);
    await button(off(page), w.send).tap();
  };
  const theirs = 800_000_000 + randomInt(100_000_000);

  // 1. Taken off by the owner.
  const first = await owner('the owner', theirs);
  const link = mail.deliver().find((one) => one.to === first.email)?.link;
  expect(link?.includes('/confirm-email#'), 'no email that confirms the address');
  await done(first.call('POST', '/api/v1/me/email/confirm', { token: link.split('#')[1] }), 'confirming the address');
  const opened = (page) => off(page).locator('summary');
  await inBothLanguages(first.page, SECURITY, opened, 'taking Telegram off, closed');
  // The address is new: the page says from when it can be done, and has no form.
  await first.page.goto(`${BASE}/en${SECURITY}`, { waitUntil: 'networkidle' });
  await opened(first.page).tap();
  await off(first.page).getByText(w.notBefore.split('{date}')[0], { exact: false }).waitFor();
  expect(await off(first.page).locator('form').count() === 0, 'it can be asked with a new address');
  settlesIn(first.id);
  if (shots) {
    for (const lang of ['am', 'en']) {
      for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
        await first.page.setViewportSize(size);
        await first.page.goto(`${BASE}/${lang}${SECURITY}`, { waitUntil: 'networkidle' });
        await opened(first.page).click();
        await accessible(first.page, `taking Telegram off, open (${lang}, ${device})`);
        await off(first.page).locator('form').evaluate((element) => element.scrollIntoView({ block: 'center' }));
        await first.page.screenshot({ path: `${shots}/telegram-off-ask-${device}-${lang}.png` });
      }
    }
  }
  await first.page.goto(`${BASE}/en${SECURITY}`, { waitUntil: 'networkidle' });
  await type(first.page, 'not the right one');
  await off(first.page).getByText(words.en.apiErrors.current_password_wrong).waitFor();
  expect((await first.call('GET', '/api/v1/me/telegram')).body.state === 'connected', 'taken off with a wrong password');
  await off(first.page).locator('input[name=password]').fill(PASSWORD);
  await button(off(first.page), w.send).tap();
  await off(first.page).getByText(w.waitingTitle).waitFor();
  await off(first.page).getByText(w.waitingForEmail).waitFor();
  // No other Telegram account is offered meanwhile.
  await main(first.page).locator('section[aria-labelledby=telegram]').waitFor({ state: 'detached' });
  const keep = mail.deliver().find((one) => one.link?.includes('/keep-telegram#'));
  expect(keep?.to === first.email, 'no email with a link that calls it back');
  await inBothLanguages(first.page, SECURITY, (page, lang) => off(page).getByText(words[lang].telegramOff.waitingEmail), 'taking Telegram off, waiting', { shots, name: 'telegram-off-waiting' });
  // That Telegram account does not sign in any more.
  const stranger = await open('somebody else');
  await stranger.goto(`${BASE}/en`);
  const asStranger = caller(stranger);
  const signIn = await done(asStranger('POST', '/api/v1/auth/telegram/sign-in', { language: 'en' }), 'a sign-in');
  await telegramSends(theirs, { text: `/start ${signIn.link.split('start=')[1]}` });
  const number = `+2519${randomInt(1e7, 1e8)}`;
  const shown = await telegramSends(theirs, { contact: { phone_number: number, first_name: 'Journey', user_id: theirs } });
  const refused = await done(asStranger('POST', '/api/v1/auth/telegram/sign-in/code', { code: codeOf(shown) }), 'the code');
  expect(refused.state === 'refused' && refused.reason === 'telegram_being_removed', `that Telegram account: ${JSON.stringify(refused)}`);
  console.log('1 with the password the Telegram account stops at once; the page says until when it can be called back');

  // 2. Called back with the link in the email, by somebody who is not signed in.
  const mailbox = await open('the mailbox');
  const path = new URL(keep.link).pathname.replace(/^\/(en|am)/, '') + new URL(keep.link).hash;
  for (const lang of ['am', 'en']) {
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await mailbox.setViewportSize(size);
      await mailbox.goto('about:blank');
      await mailbox.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
      await button(main(mailbox), words[lang].telegramOff.keep).waitFor();
      expect(!mailbox.url().includes('#'), 'the link stays in the address');
      await accessible(mailbox, `keeping the Telegram account (${lang}, ${device})`);
      if (shots) await mailbox.screenshot({ path: `${shots}/telegram-keep-${device}-${lang}.png` });
    }
  }
  await button(main(mailbox), w.keep).tap();
  await main(mailbox).getByText(w.kept).waitFor();
  await main(mailbox).getByRole('link', { name: w.newPassword }).waitFor();
  expect((await first.call('GET', '/api/v1/me')).status === 401, 'whoever asked is still signed in');
  expect(mail.deliver().some((one) => one.to === first.email && one.subject.includes('Your Telegram account stays')), 'the owner is not told by email');
  console.log('2 the link in the email keeps the Telegram account and signs everybody out');

  // 3. Asked again; seven days pass.
  await done(first.call('POST', '/api/v1/auth/email/sign-in', { email: first.email, password: PASSWORD }), 'signing in');
  await first.page.goto(`${BASE}/en${SECURITY}`, { waitUntil: 'networkidle' });
  await type(first.page, PASSWORD);
  await off(first.page).getByText(w.waitingTitle).waitFor();
  mail.deliver();
  aWeekPasses(first.id);
  const last = mail.deliver();
  await first.page.goto(`${BASE}/en${SECURITY}`, { waitUntil: 'networkidle' });
  await main(first.page).locator('section[aria-labelledby=telegram]').waitFor();
  expect(await off(first.page).count() === 0, 'there is still a Telegram account to take off');
  const me = (await first.call('GET', '/api/v1/me')).body;
  expect(me.phone === null, `the number stayed: ${me.phone}`);
  expect([...last, ...mail.deliver()].some((one) => one.subject.includes('was taken off')), 'the owner is not told that it is final');
  console.log('3 seven days later the account has no Telegram and no number; another one can be connected');

  // 4. Without a confirmed address, with an order: two members of staff.
  const second = await owner('another owner', theirs);
  const zones = (await second.call('GET', '/api/v1/delivery/zones')).body;
  const address = await done(second.call('POST', '/api/v1/me/addresses', { recipient_name: 'Demo Buyer', phone: `0911${String(randomInt(0, 1e6)).padStart(6, '0')}`, delivery_area_id: zones.find((zone) => zone.areas.length).areas[0].id, landmark: 'Demo building' }), 'the address');
  const found = await findOffers(second.call, (own) => own.slice(0, 1));
  await done(second.call('PUT', `/api/v1/cart/items/${found.offers[0].id}`, { quantity: 1 }), 'the cart');
  const deliveries = [{ store_slug: found.store, method: 'seller_rider' }];
  const quote = await done(second.call('POST', '/api/v1/checkout/quote?lang=en', { address_id: address.id, deliveries }), 'the quote');
  const order = await done(second.call('POST', '/api/v1/checkout?lang=en', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `journey-telegram-off-${RUN}` }), 'the order');
  settlesIn(second.id);
  await second.page.goto(`${BASE}/en${SECURITY}`, { waitUntil: 'networkidle' });
  await type(second.page, PASSWORD);
  await off(second.page).getByText(w.forStaffTitle).waitFor();
  // Taken back while nobody has agreed, and asked once more.
  // The page is read again after each action, and its buttons rest until then.
  await button(off(second.page), w.withdraw).and(second.page.locator(':enabled')).waitFor();
  await off(second.page).locator('input[name=password]').fill(PASSWORD);
  await button(off(second.page), w.withdraw).tap();
  await off(second.page).locator('summary').waitFor();
  await second.page.reload({ waitUntil: 'networkidle' });
  await type(second.page, PASSWORD);
  await off(second.page).getByText(w.forStaffTitle).waitFor();
  expect((await second.call('GET', '/api/v1/me/telegram')).body.state === 'connected', 'taken off before staff agreed');
  await inBothLanguages(second.page, SECURITY, (page, lang) => off(page).getByText(words[lang].telegramOff.forStaffTitle), 'waiting for staff', { shots, name: 'telegram-off-staff' });
  const staff = await (await browser.newContext({ viewport: { width: 1280, height: 900 }, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  watch(staff, 'staff');
  const refusals = await signInStaff(staff, TOTP);
  const item = (page) => page.locator('[data-removal]', { hasText: second.email });
  await inBothLanguages(staff, '/admin/accounts', item, 'a request for staff', { shots, name: 'telegram-off-desk' });
  await staff.goto(`${BASE}/en/admin/accounts`, { waitUntil: 'networkidle' });
  const title = order.seller_orders[0].items[0].title.split(/\s+/).filter((word) => word.length >= 3)[0];
  await item(staff).locator('input[name=order_code]').fill(order.code);
  await item(staff).locator('input[name=item]').fill(title);
  await item(staff).locator('input[name=ordered_on]').fill(new Intl.DateTimeFormat('en-CA', { timeZone: 'Africa/Addis_Ababa' }).format(new Date()));
  await button(item(staff), words.en.admin.removalCheck).click();
  await item(staff).getByText(words.en.admin.removalCheckedYou).waitFor();
  await inBothLanguages(staff, '/admin/accounts', item, 'a checked request', { shots, name: 'telegram-off-checked' });
  await staff.goto(`${BASE}/en/admin/accounts`, { waitUntil: 'networkidle' });
  expect(await button(item(staff), words.en.admin.removalApprove).count() === 0, 'whoever checked it can approve it');
  await item(staff).locator('input[name=reason]').fill('Demo: the person called and wants to keep it.');
  await button(item(staff), words.en.admin.removalStopFor.replace('{name}', 'Sara (DEMO)')).click();
  await item(staff).waitFor({ state: 'detached' });
  await second.page.goto(`${BASE}/en${SECURITY}`, { waitUntil: 'networkidle' });
  await off(second.page).locator('summary').waitFor();
  expect((await second.call('GET', '/api/v1/me/telegram')).body.state === 'connected', 'the Telegram account did not stay');
  console.log('4 without a confirmed address two members of staff agree first; nothing changes before, and they can keep it');

  nothingElseWentWrong([['the owner', 400], ['the owner', 401], ...Array.from({ length: refusals }, () => ['staff', 401])]);
  console.log('TELEGRAM OFF FOR GOOD: ALL PASSED');
} finally {
  mail.stop();
  await browser.close();
}
