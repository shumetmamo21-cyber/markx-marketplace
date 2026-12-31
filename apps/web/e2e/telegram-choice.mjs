// F-35, decided by the founder (D-120): when someone continues with
// Telegram and no MarkX account has that Telegram account, MarkX asks first,
// "Create a new account" or "Sign in with email and connect Telegram", and
// makes nothing until they choose. In a real browser against a running API
// (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data), with
// the question on, as MarkX ships:
//
//   MARKX_TELEGRAM_WEBHOOK_SECRET=... MARKX_TELEGRAM_BOT_USERNAME=... \
//     node e2e/telegram-choice.mjs [screenshot-dir]
//
// Telegram is played by this script: it calls the API's webhook with the
// test-only secret, as Telegram would. Nothing is sent to or received from
// Telegram.
//
// 1. A new person on a phone continues with Telegram and shares their
//    number: the bot and the page ask the question, in English (and in
//    Amharic for a second person), and nobody is signed in yet. They choose
//    "Create a new account" and are signed in with the number Telegram
//    confirmed.
// 2. A person who made an account with an email address, in another
//    browser, continues with Telegram there: they choose "Sign in with email
//    and connect Telegram", sign in, and their email account now has the
//    Telegram account and its number. No second account is made.
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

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
const digits = (n) => Array.from({ length: n }, () => randomInt(10)).join('');
const RUN = digits(8);
const PASSWORD = 'journey-only-password-1';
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

async function fits(page, label) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide <= 0, `${label} is ${wide}px wider than the screen`);
}

async function shot(page, name) {
  if (shots) await page.screenshot({ path: `${shots}/telegram-choice-${name}.png`, fullPage: true });
}

async function me(page) {
  return page.evaluate(async () => {
    const r = await fetch('/api/v1/me');
    return { status: r.status, body: r.status === 200 ? await r.json() : null };
  });
}

/** A button under the bot's message, pressed. */
async function presses(from, data) {
  const update = { update_id: ++updateId, callback_query: { id: '1', from: { id: from, is_bot: false, first_name: 'Journey' }, message: { message_id: 2, date: Math.floor(Date.now() / 1000), chat: { id: from, type: 'private' } }, data } };
  const r = await fetch(`${API}/api/v1/telegram/webhook`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': SECRET }, body: JSON.stringify(update) });
  expect(r.status === 200, `webhook answered ${r.status}`);
  return r.json();
}

/** Continue with Telegram up to the code: tap, open the link, share the number. */
async function toTheCode(page, label, telegramId, phone) {
  await page.getByRole('button', { name: label }).click();
  const open = page.locator('section[data-telegram-sign-in=waiting] a');
  await open.waitFor();
  const href = await open.getAttribute('href');
  const match = new RegExp(`^https://t\\.me/${BOT}\\?start=(si-[A-Za-z0-9_-]{43})$`).exec(href);
  expect(match, `link: ${href}`);
  await telegramSends(telegramId, { text: `/start ${match[1]}` });
  return telegramSends(telegramId, { contact: { phone_number: phone, first_name: 'Journey', user_id: telegramId } });
}

/** The same, and the code typed on the page (F-25, D-130): the question. */
async function toTheQuestion(page, label, telegramId, phone) {
  const answer = await toTheCode(page, label, telegramId, phone);
  await signInBox(page).waitFor({ timeout: 15_000 });
  await typeCode(signInBox(page), codeOf(answer));
  return answer;
}

const browser = await chromium.launch();
const errors = [];
const watch = (page) => page.on('console', (m) => { if (m.type() === 'error' && !/_rsc=|40[14] \((Unauthorized|Not Found)\)/.test(m.text())) errors.push(m.text().slice(0, 120)); });
try {
  // 1. A new person: asked first; "Create a new account".
  const page = await (await browser.newContext({ viewport: { width: 360, height: 800 }, hasTouch: true })).newPage();
  watch(page);
  const telegramId = 800_000_000 + randomInt(100_000_000);
  const phone = `2519${digits(8)}`;
  await page.goto(`${BASE}/en/sign-in?next=/en/cart`);
  const asked = await toTheCode(page, 'Continue with Telegram', telegramId, phone);
  expect(new RegExp(String.raw`No ${BRAND} account uses this Telegram account yet`).test(asked.text), `bot: ${JSON.stringify(asked)}`);
  const buttons = (asked.reply_markup?.inline_keyboard || []).slice(1).map((row) => row[0].text);
  expect(buttons.length === 2 && /Create a new account/.test(buttons[0]) && /Sign in with email and connect Telegram/.test(buttons[1]), `bot buttons: ${JSON.stringify(buttons)}`);
  // Pressed in the bot before the code is typed here, a choice makes nothing.
  const early = await presses(telegramId, 'si:email');
  expect(/First type the code/.test(early.text) && codeOf(early) === codeOf(asked), `pressed too early: ${JSON.stringify(early)}`);
  await signInBox(page).waitFor({ timeout: 15_000 });
  expect((await me(page)).status === 401, 'signed in before the code');
  await typeCode(signInBox(page), codeOf(asked));
  const question = page.locator('section[data-telegram-sign-in=choosing]');
  // The page opens on what was pressed; the other choice is one tap away.
  await question.locator('input[name=email]').waitFor({ timeout: 15_000 });
  await question.getByRole('button', { name: 'Back to the two choices' }).click();
  await question.getByText(`No ${BRAND} account uses this Telegram account yet`).waitFor({ timeout: 15_000 });
  await question.getByText('Nothing is made until you choose.', { exact: false }).waitFor();
  expect((await me(page)).status === 401, 'signed in before choosing');
  await checkAccessibility(page, 'Telegram question (en)');
  await fits(page, '/en/sign-in, the question');
  await shot(page, 'question-en');
  console.log('1a the bot and the page ask first; nobody is signed in yet');
  await question.getByRole('button', { name: 'Create a new account' }).click();
  await page.waitForURL((url) => url.pathname === '/en/cart', { timeout: 20_000 });
  const made = await me(page);
  expect(made.status === 200 && made.body.phone === `+${phone}` && made.body.session_kind === 'customer', `me: ${JSON.stringify(made)}`);
  console.log('1b "Create a new account": signed in, phone confirmed by Telegram');

  // The question in Amharic, for a second person (left unanswered: it expires).
  const amPage = await (await browser.newContext({ viewport: { width: 360, height: 800 } })).newPage();
  watch(amPage);
  await amPage.goto(`${BASE}/am/sign-in`);
  await toTheQuestion(amPage, 'በቴሌግራም ቀጥል', 800_000_000 + randomInt(100_000_000), `2519${digits(8)}`);
  const amQuestion = amPage.locator('section[data-telegram-sign-in=choosing]');
  await amQuestion.getByRole('button', { name: 'አዲስ መለያ ፍጠር' }).waitFor({ timeout: 15_000 });
  await amQuestion.getByRole('button', { name: 'በኢሜይል ግባና ቴሌግራምን አገናኝ' }).waitFor();
  await checkAccessibility(amPage, 'Telegram question (am)');
  await fits(amPage, '/am/sign-in, the question');
  await shot(amPage, 'question-am');
  await amPage.context().close();
  console.log('1c the question in Amharic');

  // 1d. "Create a new account" pressed in the bot: nothing before the code, and
  // with the code typed the person is signed in at once.
  const inBot = await (await browser.newContext({ viewport: { width: 360, height: 800 }, hasTouch: true })).newPage();
  watch(inBot);
  const botTelegram = 800_000_000 + randomInt(100_000_000);
  await inBot.goto(`${BASE}/en/sign-in?next=/en/cart`);
  const shown = await toTheCode(inBot, 'Continue with Telegram', botTelegram, `2519${digits(8)}`);
  await presses(botTelegram, 'si:create');
  await signInBox(inBot).waitFor({ timeout: 15_000 });
  await inBot.waitForTimeout(3_000); // one round of asking the API
  expect((await me(inBot)).status === 401, 'the button in the bot signed somebody in without the code');
  await typeCode(signInBox(inBot), codeOf(shown));
  await inBot.waitForURL((url) => url.pathname === '/en/cart', { timeout: 20_000 });
  expect((await me(inBot)).status === 200, 'not signed in');
  await inBot.context().close();
  console.log('1d chosen in the bot: nothing happens before the code is typed on the page');

  // 2. An email account connects Telegram instead of getting a second account.
  const email = `journey.choice.${RUN}@example.com`;
  const registering = await (await browser.newContext({ viewport: { width: 360, height: 800 }, hasTouch: true })).newPage();
  watch(registering);
  await registering.goto(`${BASE}/en/register`);
  await registering.getByLabel('Your name').fill('Journey Choice Buyer');
  await registering.locator('input[name=email]').fill(email);
  await registering.locator('input[name=password]').fill(PASSWORD);
  await registering.getByRole('button', { name: 'Create account', exact: true }).tap();
  await registering.waitForURL((url) => !url.pathname.endsWith('/register'), { timeout: 20_000 });
  const account = await me(registering);
  expect(account.status === 200 && account.body.email === email && !account.body.phone, `registered: ${JSON.stringify(account)}`);
  await registering.context().close();
  console.log('2a an account made with an email address, in another browser');

  const other = await (await browser.newContext({ viewport: { width: 360, height: 800 }, hasTouch: true })).newPage();
  watch(other);
  const otherTelegram = 800_000_000 + randomInt(100_000_000);
  const otherPhone = `2519${digits(8)}`;
  await other.goto(`${BASE}/en/sign-in?next=/en/account`);
  await toTheQuestion(other, 'Continue with Telegram', otherTelegram, otherPhone);
  const choice = other.locator('section[data-telegram-sign-in=choosing]');
  await choice.getByRole('button', { name: 'Sign in with email and connect Telegram' }).click();
  await choice.locator('input[name=email]').fill(email);
  await choice.locator('input[name=password]').fill(PASSWORD);
  await checkAccessibility(other, 'Telegram question, the email way (en)');
  await fits(other, '/en/sign-in, the email way');
  await shot(other, 'email-way');
  await choice.getByRole('button', { name: 'Sign in and connect Telegram' }).tap();
  await other.waitForURL((url) => url.pathname === '/en/account', { timeout: 20_000 });
  const connected = await me(other);
  expect(connected.status === 200 && connected.body.id === account.body.id, `not the email account: ${JSON.stringify(connected)}`);
  expect(connected.body.email === email && connected.body.phone === `+${otherPhone}`, `Telegram's number not on the email account: ${JSON.stringify(connected)}`);
  const telegram = await other.evaluate(async () => (await fetch('/api/v1/me/telegram')).json());
  expect(telegram.state === 'connected', `telegram: ${JSON.stringify(telegram)}`);
  console.log('2b "Sign in with email and connect Telegram": the same account, now with Telegram and its number');

  console.log('console errors:', errors.length ? errors : 'none');
  if (errors.length) process.exitCode = 1;
  else console.log('telegram choice journey: passed');
} finally {
  await browser.close();
}
