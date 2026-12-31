// F-36, decided by the founder (D-121): signing in with Telegram never
// connects to an existing account just because the phone number matches.
// Someone a shop added by phone number, before D-127 ended that, gets in with
// an invitation link made for them (nobody new is added by a number:
// `team-invitation.mjs`). In a real browser against a running API (8000) and web app
// (3000) filled by scripts/seed_demo.py (DEMO data), as MarkX ships (the
// question of F-35 on):
//
//   MARKX_TELEGRAM_WEBHOOK_SECRET=... MARKX_TELEGRAM_BOT_USERNAME=... \
//     node e2e/invitation-link.mjs [screenshot-dir]
//
// The API runs with the fake SMS sender on (the demo shop's owner signs in
// with a code) and the bot set to TEST-ONLY values. Telegram is played by
// this script: it calls the API's webhook with the test-only secret, as
// Telegram would. Nothing is sent to or received from Telegram.
//
// 1. A demo shop has a manager who was added by a phone number nobody had an
//    account for, as before D-127 (made in the database here). The Team page
//    has nowhere to type a number any more, says that a number alone never
//    opens an account, and offers "Make an invitation link" for that member
//    (English and Amharic).
// 2. A stranger who holds that number continues with Telegram: asked first,
//    as anyone new; "Create a new account" is refused in words (English and
//    Amharic); nobody is signed in.
// 3. The owner makes the link and copies it (and is told when copying does
//    not work). An older link stops working when a newer one is made; a link
//    opened with another number is refused and used up; the newest link,
//    with the number that was typed, connects Telegram.
// 4. The person continues with Telegram on the website: signed in at once,
//    with the shop in their account. The Team page offers no link any more.
// 5. The owner removes the member again (the demo shop stays as it was).
// 6. An applicant whose shop MarkX has not approved yet is told, instead of
//    being offered a link, that people are invited after the approval (English
//    and Amharic); the application is closed again.
import { execFileSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

import { checkAccessibility } from './a11y.mjs';
import { codeOf, signInBox, typeCode } from './telegram-code.mjs';
import { BRAND } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const BASE = process.env.MARKX_WEB_ORIGIN || 'http://localhost:3000';
const API = process.env.MARKX_API_ORIGIN || 'http://127.0.0.1:8000';
const SECRET = process.env.MARKX_TELEGRAM_WEBHOOK_SECRET;
const BOT = process.env.MARKX_TELEGRAM_BOT_USERNAME;
const shots = process.argv[2];
if (!(SECRET && BOT)) throw new Error("set MARKX_TELEGRAM_WEBHOOK_SECRET and MARKX_TELEGRAM_BOT_USERNAME to the API's test-only values");
// The API's own code, to make what no page makes any more: a team member as
// MarkX made them before D-127, on an account made from a typed number.
const API_DIR = process.env.MARKX_API_DIR || fileURLToPath(new URL('../../api', import.meta.url));
const addedByNumberBefore = (sellerId, phone) => execFileSync('uv', ['run', 'python', '-c', `
import sys, uuid
from markx import registry
from markx.accounts import service as accounts
from markx.core.db import session_scope
from markx.sellers.models import SellerMember
with session_scope() as db:
    user = accounts.get_or_create_user_by_phone(db, accounts.parse_phone(sys.argv[2]))
    db.add(SellerMember(seller_id=uuid.UUID(sys.argv[1]), user_id=user.id, role="manager"))
`, sellerId, phone], { cwd: API_DIR, stdio: ['ignore', 'ignore', 'inherit'] });
const digits = (n) => Array.from({ length: n }, () => randomInt(10)).join('');
// The owner of the demo shop Bole Phone House (seed_demo).
const OWNER = '0911000902';
let updateId = randomInt(1_000_000_000);

function expect(condition, message) {
  if (!condition) throw new Error(message);
}

/** Telegram delivering one message from this Telegram account to the bot. */
async function telegramSends(from, message) {
  const update = { update_id: ++updateId, message: { message_id: 1, date: Math.floor(Date.now() / 1000), from: { id: from, is_bot: false, first_name: 'Journey' }, chat: { id: from, type: 'private' }, ...message } };
  const r = await fetch(`${API}/api/v1/telegram/webhook`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': SECRET }, body: JSON.stringify(update) });
  expect(r.status === 200, `webhook answered ${r.status}`);
  return r.json();
}

const shares = (from, phone) => telegramSends(from, { contact: { phone_number: phone, first_name: 'Journey', user_id: from } });

async function fits(page, label) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide <= 0, `${label} is ${wide}px wider than the screen`);
}

async function shot(page, name) {
  if (shots) await page.screenshot({ path: `${shots}/invitation-link-${name}.png`, fullPage: true });
}

function caller(page) {
  return (method, path, body) => page.evaluate(async ([m, p, b]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const r = await fetch(p, { method: m, cache: 'no-store', headers: { 'Content-Type': 'application/json', 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf }, body: b ? JSON.stringify(b) : undefined });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, path, body]);
}

/** A demo phone signs in with the code the fake SMS sender kept. */
async function signInByCode(page, phone) {
  await page.goto(`${BASE}/en/sign-in`);
  const call = caller(page);
  const asked = await call('POST', '/api/v1/auth/otp/request', { phone, language: 'en' });
  expect(asked.status === 200 || asked.status === 202, `code for ${phone}: ${asked.status} ${JSON.stringify(asked.body)}`);
  const inbox = (await call('GET', `/api/v1/dev/sms-inbox?phone=${phone}`)).body;
  const verified = await call('POST', '/api/v1/auth/otp/verify', { phone, code: inbox.at(-1).text.match(/\b\d{6}\b/)[0] });
  expect(verified.status === 200, `sign-in ${phone}: ${verified.status}`);
  return call;
}

/** Continue with Telegram: tap, open the sign-in link, share the number, and
 * type the code the bot shows (F-25, D-130). */
async function continueWithTelegram(page, label, telegramId, phone) {
  await page.getByRole('button', { name: label }).click();
  const open = page.locator('section[data-telegram-sign-in=waiting] a');
  await open.waitFor();
  const href = await open.getAttribute('href');
  const match = new RegExp(`^https://t\\.me/${BOT}\\?start=(si-[A-Za-z0-9_-]{43})$`).exec(href);
  expect(match, `link: ${href}`);
  await telegramSends(telegramId, { text: `/start ${match[1]}` });
  const answer = await shares(telegramId, phone);
  await typeCode(signInBox(page), codeOf(answer));
  return answer;
}

/** The owner presses the button in the member's row: returns the link's payload. */
async function makeLink(row, label) {
  await row.getByRole('button', { name: label }).click();
  const shown = row.locator('[data-invitation-link]');
  await shown.waitFor({ timeout: 15_000 });
  const link = (await shown.innerText()).trim();
  const match = new RegExp(`^https://t\\.me/${BOT}\\?start=(iv-[A-Za-z0-9_-]{43})$`).exec(link);
  expect(match, `invitation link: ${link}`);
  return match[1];
}

async function signedIn(page) {
  return page.evaluate(async () => (await fetch('/api/v1/me', { cache: 'no-store' })).status);
}

const browser = await chromium.launch();
const errors = [];
// Set once the member is added and cleared once the owner has removed them:
// a journey that fails on the way still frees the demo shop's seat.
let removeLeftover = null;
const watch = (page) => page.on('console', (m) => { if (m.type() === 'error' && !/_rsc=|40[14] \((Unauthorized|Not Found)\)/.test(m.text())) errors.push(m.text().slice(0, 120)); });
try {
  const local = `09${digits(8)}`; // what the owner types
  const phone = `251${local.slice(1)}`; // the same number, as Telegram shares it
  const shownPhone = `+${phone}`;
  const personTelegram = 810_000_000 + randomInt(80_000_000);
  const strangerTelegram = 900_000_000 + randomInt(80_000_000);

  // 1. A manager added by number before D-127; the page offers the link.
  const ownerContext = await browser.newContext({ viewport: { width: 360, height: 800 } });
  const owner = await ownerContext.newPage();
  watch(owner);
  const asOwner = await signInByCode(owner, OWNER);
  const sellerId = (await asOwner('GET', '/api/v1/me')).body.sellers[0].seller_id;
  addedByNumberBefore(sellerId, local);
  await owner.goto(`${BASE}/en/seller/${sellerId}/team`);
  await owner.getByText('A phone number alone never opens an account', { exact: false }).first().waitFor();
  expect(await owner.locator('main input[type=tel], main input[name=phone]').count() === 0, 'the Team page has somewhere to type a number');
  const row = owner.locator('main li', { hasText: shownPhone });
  await row.waitFor({ timeout: 15_000 });
  removeLeftover = async () => {
    const added = (await asOwner('GET', `/api/v1/seller/${sellerId}/members`)).body.find((m) => m.phone === shownPhone);
    if (added) await asOwner('DELETE', `/api/v1/seller/${sellerId}/members/${added.id}`);
  };
  await row.getByText('Added by phone number and has not signed in yet.', { exact: false }).waitFor();
  await row.getByRole('button', { name: 'Make an invitation link' }).waitFor();
  expect(await owner.locator('main li', { hasText: 'You' }).getByRole('button', { name: 'Make an invitation link' }).count() === 0, 'the owner is offered a link for their own account');
  await checkAccessibility(owner, 'team page, a member to invite (en)');
  await fits(owner, '/en/seller/…/team');
  console.log('1 a manager added by number before D-127; the Team page offers "Make an invitation link", and nowhere to type a number');

  // 2. A stranger who holds the number: asked first, then refused in words.
  const stranger = await (await browser.newContext({ viewport: { width: 360, height: 800 } })).newPage();
  watch(stranger);
  await stranger.goto(`${BASE}/en/sign-in`);
  const asked = await continueWithTelegram(stranger, 'Continue with Telegram', strangerTelegram, phone);
  expect(new RegExp(String.raw`No ${BRAND} account uses this Telegram account yet`).test(asked.text), `bot: ${JSON.stringify(asked)}`);
  const question = stranger.locator('section[data-telegram-sign-in=choosing]');
  await question.getByRole('button', { name: 'Create a new account' }).waitFor({ timeout: 15_000 });
  expect(await signedIn(stranger) === 401, 'signed in before choosing');
  await question.getByRole('button', { name: 'Create a new account' }).click();
  const refused = stranger.locator('section[data-telegram-sign-in=refused]');
  await refused.getByText('a phone number alone never opens an account', { exact: false }).waitFor({ timeout: 15_000 });
  await refused.getByText('ask them for your invitation link', { exact: false }).waitFor();
  expect(await signedIn(stranger) === 401, 'the number alone signed someone in');
  await checkAccessibility(stranger, 'Telegram refused: the number is on an account (en)');
  await fits(stranger, '/en/sign-in, refused');
  await shot(stranger, 'refused-en');
  // The Amharic page, opened in the same browser, carries on where the
  // sign-in was: the same refusal, in Amharic.
  await stranger.goto(`${BASE}/am/sign-in`);
  const amRefused = stranger.locator('section[data-telegram-sign-in=refused]');
  await amRefused.getByText('ስልክ ቁጥር ብቻውን ደግሞ መለያን አይከፍትም', { exact: false }).waitFor({ timeout: 15_000 });
  await amRefused.getByText('የግብዣ ሊንክዎን ይጠይቋቸው', { exact: false }).waitFor();
  await checkAccessibility(stranger, 'Telegram refused: the number is on an account (am)');
  await fits(stranger, '/am/sign-in, refused');
  await shot(stranger, 'refused-am');
  // "Start again", in Amharic: asked again, and refused again.
  await continueWithTelegram(stranger, 'እንደገና ጀምር', strangerTelegram, phone);
  await stranger.locator('section[data-telegram-sign-in=choosing]').getByRole('button', { name: 'አዲስ መለያ ፍጠር' }).click({ timeout: 15_000 });
  await amRefused.getByText('ስልክ ቁጥር ብቻውን ደግሞ መለያን አይከፍትም', { exact: false }).waitFor({ timeout: 15_000 });
  expect(await signedIn(stranger) === 401, 'the number alone signed someone in (am)');
  console.log('2 a stranger with the number: asked first, "Create a new account" refused in English and Amharic; nobody signed in');

  // 3. The owner makes the link (English, then Amharic: the newer one ends the older).
  const first = await makeLink(row, 'Make an invitation link');
  await row.getByText('Invitation link — give it only to this person').waitFor();
  await row.getByText('Works until', { exact: false }).waitFor();
  await checkAccessibility(owner, 'team page, the invitation link shown (en)');
  await fits(owner, '/en/seller/…/team, the link');
  await shot(owner, 'link-en');
  await ownerContext.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: BASE });
  await row.getByRole('button', { name: 'Copy the link' }).click();
  await row.getByText('Copied.', { exact: true }).waitFor();
  const copied = await owner.evaluate(() => navigator.clipboard.readText());
  expect(copied === `https://t.me/${BOT}?start=${first}`, `copied: ${copied}`);
  await owner.goto(`${BASE}/am/seller/${sellerId}/team`);
  const amRow = owner.locator('main li', { hasText: shownPhone });
  const second = await makeLink(amRow, 'የግብዣ ሊንክ ፍጠር');
  await amRow.getByText('የግብዣ ሊንክ — ለዚህ ሰው ብቻ ይስጡ').waitFor();
  await checkAccessibility(owner, 'team page, the invitation link shown (am)');
  await fits(owner, '/am/seller/…/team, the link');
  await shot(owner, 'link-am');
  // A browser without a clipboard (inside another app, for example).
  await owner.evaluate(() => Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true }));
  await amRow.getByRole('button', { name: 'ሊንኩን ቅዳ' }).click();
  await amRow.getByText('መቅዳት አልተቻለም', { exact: false }).waitFor();
  await checkAccessibility(owner, 'team page, copying did not work (am)');
  expect(first !== second, 'two links are the same');
  const stale = await telegramSends(personTelegram, { text: `/start ${first}` });
  expect(/not valid, was already used or has expired/.test(stale.text), `the older link: ${JSON.stringify(stale)}`);
  // The newer link with another number: refused, and used up.
  const opened = await telegramSends(personTelegram, { text: `/start ${second}` });
  expect(new RegExp(String.raw`You were invited to ${BRAND}`).test(opened.text) && opened.reply_markup?.keyboard?.[0]?.[0]?.request_contact === true, `the bot did not ask for the number: ${JSON.stringify(opened)}`);
  const wrong = await shares(personTelegram, `2519${digits(8)}`);
  expect(/could not be accepted/.test(wrong.text), `another number: ${JSON.stringify(wrong)}`);
  const again = await telegramSends(personTelegram, { text: `/start ${second}` });
  expect(/not valid, was already used or has expired/.test(again.text), `a used link: ${JSON.stringify(again)}`);
  // A new link, and the number that was typed: connected.
  await owner.goto(`${BASE}/en/seller/${sellerId}/team`);
  const third = await makeLink(owner.locator('main li', { hasText: shownPhone }), 'Make an invitation link');
  await telegramSends(personTelegram, { text: `/start ${third}` });
  const accepted = await shares(personTelegram, phone);
  expect(new RegExp(String.raw`Your Telegram is now connected to your ${BRAND} account`).test(accepted.text), `accepted: ${JSON.stringify(accepted)}`);
  console.log('3 the link: copied, or said not to be; an older one ends, another number is refused and uses it up, the right number connects Telegram');

  // 4. The person signs in with Telegram, at once, and has the shop.
  const person = await (await browser.newContext({ viewport: { width: 360, height: 800 } })).newPage();
  watch(person);
  await person.goto(`${BASE}/en/sign-in?next=/en/account`);
  await continueWithTelegram(person, 'Continue with Telegram', personTelegram, phone);
  await person.waitForURL((url) => url.pathname === '/en/account', { timeout: 20_000 });
  const me = await person.evaluate(async () => (await fetch('/api/v1/me', { cache: 'no-store' })).json());
  expect(me.phone === shownPhone && me.sellers.length === 1 && me.sellers[0].seller_id === sellerId && me.sellers[0].role === 'manager', `me: ${JSON.stringify(me)}`);
  const dashboard = await person.goto(`${BASE}/en/seller/${sellerId}`);
  expect(dashboard.status() === 200, `the shop's dashboard answered ${dashboard.status()}`);
  await owner.reload();
  const member = owner.locator('main li', { hasText: shownPhone });
  await member.waitFor();
  expect(await member.getByRole('button', { name: 'Make an invitation link' }).count() === 0, 'a link is still offered for someone who signed in');
  // The stranger with the number is now refused at once: the account has its own Telegram account.
  await stranger.goto(`${BASE}/en/sign-in`);
  await stranger.locator('section[data-telegram-sign-in=refused]').waitFor({ timeout: 15_000 });
  await continueWithTelegram(stranger, 'Start again', strangerTelegram, phone);
  await stranger.locator('section[data-telegram-sign-in=refused]').getByText('already used with a different Telegram account', { exact: false }).waitFor({ timeout: 15_000 });
  expect(await signedIn(stranger) === 401, 'the stranger was signed in');
  console.log('4 the person signs in with Telegram and has the shop; no link is offered any more; the stranger stays out');

  // 5. The demo shop as it was.
  await member.getByRole('button', { name: 'Remove from the team' }).click();
  await member.waitFor({ state: 'detached', timeout: 15_000 });
  removeLeftover = null;
  // Removed from the team, the person's sign-in no longer opens the shop.
  const after = await person.goto(`${BASE}/en/seller/${sellerId}`);
  const meAfter = await person.evaluate(async () => (await fetch('/api/v1/me', { cache: 'no-store' })).json());
  expect(meAfter.sellers.length === 0, `still in the team: ${JSON.stringify(meAfter.sellers)} (page ${after.status()})`);
  console.log('5 the member removed again; their sign-in no longer opens the shop');

  // 6. A shop MarkX has not approved yet adds nobody, and says so.
  const applicantPhone = `09${digits(8)}`;
  const applicant = await (await browser.newContext({ viewport: { width: 360, height: 800 } })).newPage();
  watch(applicant);
  const asApplicant = await signInByCode(applicant, applicantPhone);
  const tin = digits(10);
  const applied = await asApplicant('POST', '/api/v1/seller/applications', {
    kind: 'business', legal_name: 'Demo Waiting Shop PLC', trade_name: 'Demo Waiting Shop', tin,
    licence_number: `AA/14/2/${tin.slice(-6)}/2019`, contact_phone: applicantPhone, shop_address: 'Piassa, demo lane (demo)',
  });
  expect(applied.status === 201, `apply: ${applied.status} ${JSON.stringify(applied.body)}`);
  for (const [lang, words, make] of [['en', 'You can invite team members once it is approved.', 'Make an invitation link'], ['am', 'የቡድን አባላትን መጋበዝ የሚችሉት ሱቅዎ ከጸደቀ በኋላ ነው።', 'የግብዣ ሊንክ ፍጠር']]) {
    await applicant.goto(`${BASE}/${lang}/seller/${applied.body.id}/team`);
    await applicant.locator('[data-cannot-invite]').getByText(words, { exact: false }).waitFor();
    expect(await applicant.getByRole('button', { name: make }).count() === 0, `a link is offered before the approval (${lang})`);
    await checkAccessibility(applicant, `team page of a shop not approved yet (${lang})`);
    await fits(applicant, `/${lang}/seller/…/team, not approved yet`);
  }
  const closed = await asApplicant('POST', `/api/v1/seller/${applied.body.id}/close`);
  expect(closed.status === 200, `close the application: ${closed.status}`);
  console.log('6 a shop not approved yet: the Team page says when people can be invited, and offers no link');

  console.log('console errors:', errors.length ? errors : 'none');
  if (errors.length) process.exitCode = 1;
  else console.log('invitation link journey: passed');
} finally {
  if (removeLeftover) await removeLeftover().catch(() => {});
  await browser.close();
}
