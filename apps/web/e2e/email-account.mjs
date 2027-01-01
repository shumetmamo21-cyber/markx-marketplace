// Email and password for everyone (D-119, the founder's decision of 9
// December 2026, which replaced "Telegram only", SI-1), on a 360-pixel phone
// with a touch screen, in a real browser against a running API (8000) and
// web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/email-account.mjs [screenshot-folder]
//
// 1. A visitor: the sign-in page offers "Continue with email" first, in
//    green, and a link to make an account (Telegram, when this server has
//    it, between them and outlined). axe finds nothing; it fits 360 px.
// 2. They make an account: a name, an email address typed with capital
//    letters, and a password. They are signed in at once; the account page
//    shows the address in lower case, "Not yet confirmed", and how to
//    recover the account.
// 3. They sign out. A wrong password and an address nobody has get exactly
//    the same words. "Forgot password?" says how to recover: through
//    Telegram, or through MarkX staff. They sign in with the right
//    password, the address typed in capitals this time.
// 4. They order the Tecno: an address, the review, the order. (An account
//    with no confirmed phone number orders within a guest's limits too,
//    P-119-12; one order is well within them.)
// 5. "Become a seller" from the side menu: the application, filled on the
//    phone and sent for review once its documents and payout account are
//    added (through the API; the seller journeys drive those screens).
// 6. Staff approve the shop through the API. The same account, still the
//    one made with email, now has "Your shop" in the menu, which opens the
//    shop's dashboard. Then the order is cancelled, so its Tecno is back on
//    sale for the journeys after this one.
//
// Each run makes one new account, with an address at example.com that never
// receives anything (MarkX sends no email), and one new demo shop.
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { checkAccessibility } from './a11y.mjs';
import { unusedCode } from './staff-code.mjs';
import { choosePlace } from './place.mjs';
import { BRAND } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const BASE = process.env.MARKX_WEB_ORIGIN || 'http://localhost:3000';
const SECRET = process.env.MARKX_DEMO_TOTP_SECRET;
if (!SECRET) throw new Error('set MARKX_DEMO_TOTP_SECRET to the demo staff authenticator secret');
const shots = process.argv[2];
const digits = (n) => Array.from({ length: n }, () => randomInt(10)).join('');
const RUN = digits(8);
const EMAIL = `journey.${RUN}@example.com`;
// Made for this run only: a test value, never a real person's password.
const PASSWORD = `journey walk ${digits(6)} ${digits(4)}`;
const TIN = `7${digits(9)}`;
const SHOP_PHONE = `0913${digits(6)}`;
const PHONE = { viewport: { width: 360, height: 800 }, hasTouch: true, isMobile: true };
const GREEN = 'rgb(17, 105, 78)';
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC', 'base64').toString('base64');

const errors = [];
// While a refusal is the point (a wrong password, an unknown address, a
// staff code already used), the browser's "401" for it is not an error.
let refusalExpected = false;

function expect(condition, message) {
  if (!condition) throw new Error(message);
}

function watch(page, who) {
  page.on('console', (m) => {
    if (m.type() !== 'error' || /_rsc=|404 \(Not Found\)/.test(m.text())) return;
    if (refusalExpected && /401 \(Unauthorized\)/.test(m.text())) return;
    errors.push(`${who}: ${m.text().slice(0, 160)}`);
  });
  page.on('pageerror', (e) => errors.push(`${who}: ${e.message.slice(0, 160)}`));
}

/** The API, called from the page as the web app calls it (cookie and CSRF). */
function caller(page) {
  return (method, path, body) => page.evaluate(async ([m, p, b]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const r = await fetch(p, { method: m, cache: 'no-store', headers: { 'Content-Type': 'application/json', 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf }, body: b ? JSON.stringify(b) : undefined });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, path, body]);
}

/** A multipart upload from the page (a document photo). */
function uploader(page) {
  return (path, fields, base64) => page.evaluate(async ([p, f, b]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const form = new FormData();
    for (const [k, v] of Object.entries(f)) form.append(k, v);
    form.append('file', new Blob([Uint8Array.from(atob(b), (c) => c.charCodeAt(0))], { type: 'image/png' }), 'doc.png');
    const r = await fetch(p, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
    return r.status;
  }, [path, fields, base64]);
}

/** The demo super administrator: phone, password and authenticator code,
 * unchanged by D-119. */
async function staffSignIn(page) {
  await page.goto(`${BASE}/en/admin`);
  await page.waitForURL(/\/en\/admin\/sign-in$/);
  await page.fill('input[name=phone]', '0911000900');
  await page.fill('input[name=password]', 'demo-only-staff-password-1');
  refusalExpected = true;
  for (let attempt = 1; ; attempt++) {
    await page.fill('input[name=totp]', await unusedCode(SECRET));
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();
    const refusal = page.locator('form [role=alert]');
    const outcome = await Promise.race([
      page.waitForURL(/\/en\/admin(?!\/sign-in)/, { waitUntil: 'commit' }).then(() => 'in'),
      refusal.waitFor().then(() => 'refused'),
    ]);
    if (outcome === 'in') {
      refusalExpected = false;
      return caller(page);
    }
    expect(attempt < 2, `staff sign-in refused: ${await refusal.innerText()}`);
    // The code of this half-minute was used already: wait for the next one.
    await page.waitForTimeout(30_000 - (Date.now() % 30_000) + 1_000);
  }
}

async function fits(page, label) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide <= 0, `${label} is ${wide}px wider than the screen`);
}

async function shot(page, name) {
  if (shots) await page.screenshot({ path: `${shots}/email-account-${name}.png`, fullPage: true });
}

/** Whether `a` comes before `b` in the page. */
async function before(a, b) {
  return a.evaluate((first, second) => Boolean(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING), await b.elementHandle());
}

const menu = (page) => page.locator('dialog#side-menu');

async function openMenu(page) {
  await page.getByRole('banner').getByRole('button', { name: 'Menu' }).tap();
  await menu(page).waitFor({ state: 'visible' });
}

/** The sign-in form's own refusal, in words. */
async function signInRefusal(page, email, password) {
  const form = page.locator('form', { has: page.locator('input[autocomplete=current-password]') });
  await form.locator('input[name=email]').fill(email);
  await form.locator('input[name=password]').fill(password);
  refusalExpected = true;
  await form.getByRole('button', { name: 'Continue with email' }).tap();
  const alert = form.getByRole('alert');
  await alert.waitFor();
  const words = (await alert.innerText()).trim();
  refusalExpected = false;
  expect(new URL(page.url()).pathname === '/en/sign-in', `refused, yet the page moved to ${page.url()}`);
  return words;
}

const browser = await chromium.launch();
try {
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  watch(page, 'email account');
  const methods = await (await page.request.get(`${BASE}/api/v1/auth/methods`)).json();
  expect(methods.email === true && methods.password_min_length >= 8, `methods: ${JSON.stringify(methods)}`);
  expect(PASSWORD.length >= methods.password_min_length, 'the journey password is shorter than the minimum');

  // 1. The sign-in page: email first and green, then (with Telegram) the
  // outlined Telegram button, then the link to make an account.
  await page.goto(`${BASE}/en/sign-in`);
  const continueEmail = page.getByRole('button', { name: 'Continue with email' });
  await continueEmail.waitFor();
  const colour = await continueEmail.evaluate((button) => [getComputedStyle(button).backgroundColor, getComputedStyle(button).color]);
  expect(colour[0] === GREEN && colour[1] === 'rgb(255, 255, 255)', `"Continue with email" is not the white-on-green main button: ${colour}`);
  const create = page.getByRole('link', { name: 'Create an account' });
  expect(await before(continueEmail, create), '"Create an account" comes before "Continue with email"');
  // Under the Telegram button, where Telegram is offered: an email account
  // opens with Telegram only once it is connected (a second account otherwise).
  const emailNote = page.getByText('Made your account with an email address? Continue with email.');
  if (methods.telegram) {
    const telegram = page.getByRole('button', { name: 'Continue with Telegram' });
    expect(await before(continueEmail, telegram) && await before(telegram, create), 'Telegram is not the second choice');
    expect(await telegram.evaluate((b) => getComputedStyle(b).backgroundColor) !== GREEN, 'Telegram is a second green main button');
    await emailNote.waitFor();
    expect(await before(telegram, emailNote), 'the note for email accounts is not under "Continue with Telegram"');
  } else {
    expect(await emailNote.count() === 0, 'the note about Telegram shows on a server without Telegram');
  }
  await checkAccessibility(page, 'sign-in, email first (en)');
  await fits(page, '/en/sign-in');
  await shot(page, 'sign-in');
  console.log(`1 sign-in page: "Continue with email" first, white on green${methods.telegram ? ', Telegram second' : ' (Telegram is off on this server)'}, then "Create an account"; 360 px`);

  // 2. Make an account.
  await create.tap();
  await page.waitForURL(`${BASE}/en/register`);
  await page.getByRole('heading', { level: 1, name: `Create your ${BRAND} account` }).waitFor();
  // People who already use MarkX with Telegram are told, before the form,
  // that they have an account; only where this server has Telegram.
  const telegramUsers = page.getByText(`Already use ${BRAND} with Telegram? Then you have an account`);
  if (methods.telegram) {
    await telegramUsers.waitFor();
    expect(await before(telegramUsers, page.getByLabel('Your name')), 'the note for Telegram users comes after the form');
  } else {
    expect(await telegramUsers.count() === 0, 'the note for Telegram users shows on a server without Telegram');
  }
  await checkAccessibility(page, 'register (en)');
  await fits(page, '/en/register');
  await page.getByLabel('Your name').fill('Journey Email Buyer');
  await page.locator('input[name=email]').fill(`Journey.${RUN}@Example.COM`);
  await page.locator('input[name=password]').fill(PASSWORD);
  await shot(page, 'register');
  await page.getByRole('button', { name: 'Create account', exact: true }).tap();
  await page.waitForURL(`${BASE}/en/account`, { timeout: 20_000 });
  const call = caller(page);
  const me = (await call('GET', '/api/v1/me')).body;
  expect(me.email === EMAIL && me.email_confirmed === false && me.phone === null && me.has_password === true && me.sign_in_method === 'password',
    `me: ${JSON.stringify({ email: me.email, email_confirmed: me.email_confirmed, phone: me.phone, has_password: me.has_password, sign_in_method: me.sign_in_method })}`);
  const ways = page.locator('section#sign-in-ways');
  await ways.getByText(`Email address: ${EMAIL}`).waitFor();
  await ways.getByText('Not yet confirmed', { exact: true }).waitFor();
  await ways.getByText(methods.telegram ? 'Connect Telegram below' : `If you forget your password, ${BRAND} support can help you back in`).waitFor();
  // "Forgot it?" under the password form: this account has no Telegram, so
  // it is sent to MarkX support, never to a Telegram sign-in (a second account).
  await ways.getByText('Forgot it? Sign out, then open “Forgot password?” on the sign-in page').waitFor();
  expect(await ways.getByText('continue with Telegram on the sign-in page').count() === 0, '"Forgot it?" sends an account without Telegram to a Telegram sign-in');
  await checkAccessibility(page, 'account, the email not yet confirmed (en)');
  await fits(page, '/en/account');
  await shot(page, 'account');
  console.log('2 account made with name, email and password: signed in; the account page shows the address in lower case, "Not yet confirmed" and how to recover it');

  // On a slow phone, before the page is awake: whoever changes their mind twice has what they chose last (D-205).
  for (const last of ['am', 'en']) {
    const other = last === 'am' ? 'en' : 'am';
    let come;
    const scripts = new Promise((go) => { come = go; });
    const hold = async (route) => { await scripts; await route.continue().catch(() => {}); };
    await page.route(/_next\/static\/.*\.js/, hold);
    await page.goto(`${BASE}/en/account`, { waitUntil: 'commit' });
    const radio = (code) => page.locator(`input[type=radio][name=language][value=${code}]`);
    for (const code of [last, other, last]) await page.locator('main label').filter({ has: radio(code) }).click();
    come();
    await page.waitForFunction(() => !window.markxEarly);
    expect(await radio(last).isChecked() && !(await radio(other).isChecked()), `${last} was chosen last, and ${other} stands there`);
    await page.unroute(/_next\/static\/.*\.js/, hold);
  }
  await page.goto(`${BASE}/en/account`, { waitUntil: 'networkidle' });

  // 3. Sign out; the same words for a wrong password and an unknown address.
  await page.getByRole('button', { name: 'Sign out', exact: true }).tap();
  await page.waitForURL(`${BASE}/en`);
  expect((await page.request.get(`${BASE}/api/v1/me`)).status() === 401, 'still signed in after signing out');
  await page.goto(`${BASE}/en/sign-in`);
  const wrong = await signInRefusal(page, EMAIL, `${PASSWORD} wrong`);
  const unknown = await signInRefusal(page, `nobody.${RUN}@example.com`, PASSWORD);
  expect(wrong === 'That email address or password is not right.', `a wrong password: "${wrong}"`);
  expect(unknown === wrong, `an unknown address got other words: "${unknown}" / "${wrong}"`);
  await checkAccessibility(page, 'sign-in, refused (en)');
  // "Forgot password?" says how to recover.
  await page.getByRole('link', { name: 'Forgot password?' }).tap();
  await page.waitForURL(`${BASE}/en/forgot-password`);
  // Where Telegram is switched off it is no way back (D-200).
  const waysBack = methods.telegram ? ['1. With Telegram', `2. With ${BRAND} support`] : [`With ${BRAND} support`];
  for (const name of waysBack) await page.getByRole('heading', { name, exact: true }).waitFor();
  if (!methods.telegram) expect(await page.getByRole('main').getByText('Telegram').count() === 0, 'the page sends people to Telegram, which is switched off');
  await checkAccessibility(page, 'forgot password (en)');
  await fits(page, '/en/forgot-password');
  await shot(page, 'forgot-password');
  await page.getByRole('link', { name: 'Back to sign in' }).tap();
  await page.waitForURL(`${BASE}/en/sign-in`);
  const form = page.locator('form', { has: page.locator('input[autocomplete=current-password]') });
  await form.locator('input[name=email]').fill(EMAIL.toUpperCase());
  await form.locator('input[name=password]').fill(PASSWORD);
  await form.getByRole('button', { name: 'Continue with email' }).tap();
  await page.waitForURL(`${BASE}/en/orders`, { timeout: 20_000 });
  const again = (await call('GET', '/api/v1/me')).body;
  expect(again.id === me.id && again.sign_in_method === 'password', 'signing in again did not open the same account');
  console.log(`3 signed out; a wrong password and an unknown address got the same words; "Forgot password?" names ${methods.telegram ? 'Telegram and ' : ''}${BRAND} staff; signed in again (address in capitals), the same account`);

  // 4. Order the Tecno.
  await page.goto(`${BASE}/en/p/tecno-spark-20?zone=bole`);
  await page.getByRole('button', { name: 'Add to cart' }).first().tap();
  await page.getByText('Added to your cart').waitFor();
  await page.goto(`${BASE}/en/cart`);
  await page.getByRole('link', { name: 'Continue to checkout' }).tap();
  await page.waitForURL(/\/en\/checkout$/);
  // A new account has no saved address: the form is open already.
  await page.locator('input[name=recipient]').waitFor();
  await page.fill('input[name=recipient]', 'Journey Email Buyer');
  await page.fill('input[name=phone]', `0911${digits(6)}`);
  await choosePlace(page, 'Bole Medhanialem');
  await page.fill('input[name=landmark]', 'Behind the Medhanialem church gate');
  await page.getByRole('button', { name: 'Save address' }).tap();
  await page.getByRole('button', { name: 'Review' }).tap();
  await page.getByText('Grand total').waitFor();
  await checkAccessibility(page, 'checkout review, an email account (en)');
  await fits(page, '/en/checkout');
  await page.getByRole('button', { name: 'Place order' }).tap();
  await page.waitForURL(/\/en\/orders\/[0-9a-f-]{36}$/, { timeout: 20_000 });
  const orderId = new URL(page.url()).pathname.split('/').at(-1);
  await shot(page, 'order');
  console.log('4 the Tecno ordered by the email account: address, review, order', orderId.slice(0, 8));

  // 5. Become a seller, from the side menu.
  await page.goto(`${BASE}/en`);
  await openMenu(page);
  await menu(page).getByText(EMAIL).waitFor();
  await menu(page).getByRole('link', { name: 'Become a seller' }).tap();
  await page.waitForURL(`${BASE}/en/seller`);
  await page.getByRole('heading', { level: 1, name: `Open a shop on ${BRAND}` }).waitFor();
  await checkAccessibility(page, 'seller application, an email account (en)');
  await fits(page, '/en/seller');
  await page.getByLabel('Legal name, as on the licence').fill('Demo Email Journey PLC');
  await page.getByLabel('Shop name buyers will see').fill(`Demo Email Shop ${RUN}`);
  await page.getByLabel('Tax number (TIN, 10 digits)').fill(TIN);
  await page.getByLabel('Business licence number').fill(`AA/14/2/${TIN.slice(-6)}/2020`);
  await page.getByLabel('Shop phone').fill(SHOP_PHONE);
  await choosePlace(page, 'Addis Ababa');
  await page.getByLabel('Address of the shop in that town').fill('Bole, demo lane (demo)');
  await page.getByLabel('Web address for your shop (optional)').fill(`demo-email-${RUN}`);
  await page.getByRole('button', { name: 'Start my application' }).tap();
  await page.waitForURL(/\/en\/seller\/[0-9a-f-]{36}$/, { timeout: 20_000 });
  const sellerId = new URL(page.url()).pathname.split('/').at(-1);
  await page.getByRole('heading', { level: 1, name: `Demo Email Shop ${RUN}` }).waitFor();
  // Its documents and payout account, through the API.
  const upload = uploader(page);
  for (const docType of ['owner_id', 'business_licence', 'tin_certificate', 'shop_photo']) {
    expect((await upload(`/api/v1/seller/${sellerId}/documents`, { doc_type: docType }, PNG)) === 201, `upload ${docType}`);
  }
  const payout = await call('PUT', `/api/v1/seller/${sellerId}/payout-account`, { kind: 'bank', provider_name: 'Demo Bank', account_name: 'Demo Email Journey PLC', account_number: `3000${TIN}` });
  expect(payout.status === 200 || payout.status === 201, `payout account: ${payout.status} ${JSON.stringify(payout.body)}`);
  // Sent for review from the phone.
  await page.reload();
  // The page reads itself again at once, and the form goes, with the words beside its button:
  // they stand for less than a tenth of a second, so the page itself notes that they came.
  await page.evaluate((words) => {
    const look = () => {
      window.saidSent ||= document.body.innerText.includes(words);
    };
    new MutationObserver(look).observe(document.body, { childList: true, subtree: true, characterData: true });
  }, `Sent. ${BRAND} will review your shop and tell you.`);
  await page.getByRole('button', { name: 'Send my application for review' }).tap();
  // What stays: what comes next, and where the application stands, without loading the page anew.
  await page.getByRole('heading', { name: `Your application is with ${BRAND}` }).waitFor();
  await page.getByText('Application: Waiting for review').waitFor();
  expect(await page.evaluate(() => window.saidSent) === true, 'the page never said that the application was sent');
  await page.reload();
  await page.getByText('Application: Waiting for review').waitFor();
  await checkAccessibility(page, 'the application, sent (en)');
  await fits(page, `/en/seller/${sellerId}`);
  await shot(page, 'applied');
  console.log('5 "Become a seller" from the menu: the application filled on the phone and sent for review');

  // 6. Staff approve the shop; the same email account now has its shop.
  const staffContext = await browser.newContext(PHONE);
  const staff = await staffContext.newPage();
  watch(staff, 'staff');
  const asStaff = await staffSignIn(staff);
  const review = await asStaff('GET', `/api/v1/admin/sellers/${sellerId}`);
  expect(review.status === 200, `staff open the application: ${review.status}`);
  for (const document of review.body.documents) {
    await asStaff('POST', `/api/v1/admin/sellers/${sellerId}/documents/${document.id}/review`, { decision: 'accepted' });
  }
  const approved = await asStaff('POST', `/api/v1/admin/sellers/${sellerId}/approve`, { verification_level: 2, shop_visited: true, payout_account_name_matches: true });
  expect(approved.status === 200, `approve: ${approved.status} ${JSON.stringify(approved.body)}`);
  await staffContext.close();
  await page.goto(`${BASE}/en`);
  await openMenu(page);
  await menu(page).getByRole('link', { name: 'Your shop' }).tap();
  await page.waitForURL(new RegExp(`/en/seller/${sellerId}`));
  await page.goto(`${BASE}/en/seller/${sellerId}`);
  await page.getByRole('heading', { level: 1, name: `Demo Email Shop ${RUN}` }).waitFor();
  await page.getByText('Shop: Active · Application: Approved').waitFor();
  const seller = (await call('GET', '/api/v1/me')).body;
  expect(seller.id === me.id && seller.email === EMAIL && seller.sellers.some((m) => m.seller_id === sellerId && m.role === 'owner'),
    'the shop does not belong to the same email account');
  await checkAccessibility(page, 'the approved shop, an email account (en)');
  await shot(page, 'shop');
  console.log('6 staff approved the shop: the same email account has "Your shop" in the menu, which opens its dashboard');

  // The order is cancelled again, so its Tecno is back on sale.
  const order = (await call('GET', `/api/v1/me/orders/${orderId}`)).body;
  for (const part of order.seller_orders.filter((p) => p.can_cancel)) {
    const cancelled = await call('POST', `/api/v1/me/orders/${orderId}/seller-orders/${part.id}/cancel`, {});
    expect(cancelled.status === 200, `cancel: ${cancelled.status} ${JSON.stringify(cancelled.body)}`);
  }
  console.log('  the journey\'s order is cancelled again: the Tecno is back on sale');

  console.log('console errors:', errors.length ? errors : 'none');
  if (errors.length) process.exitCode = 1;
  else console.log('email account journey: passed');
} finally {
  await browser.close();
}
