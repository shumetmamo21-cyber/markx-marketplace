// Signing in with Google (D-205), on a 360-pixel phone in a real browser against a running API (8000)
// and web app (3000) filled by scripts/seed_demo.py (DEMO data). Google is played on this computer
// (google-page.mjs); the API must have been started with MARKX_GOOGLE_CLIENT_ID, _CLIENT_SECRET and
// MARKX_GOOGLE_PLAYED_AT for it.
//
//   node e2e/google.mjs [screenshot-folder]
//
// 1. From the checkout somebody new signs in with Google: asked first, in both languages, then back at
//    the checkout with an account; the next time there is no question.
// 2. An address that is there and that nobody confirmed: first the password once; then Google opens it.
// 3. On the account page Google is connected, after the password, and taken off again; the only way in
//    cannot be taken off.
// 4. Somebody says no at Google; and a code that was sent along by somebody else opens nothing.
// 5. In the small browsers of other apps the button is not there, and staff never see it.
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { playGoogle } from './google-page.mjs';
import { messages } from './name.mjs';
import { accessible, BASE, caller, expect, fits, main, nothingElseWentWrong, PHONE, watch, weigh, weightOf } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const en = messages('en');
const am = messages('am');
const RUN = randomInt(1e5, 1e6);
const PASSWORD = 'journey-only-password-1';
const NEW = `liya${RUN}@gmail.com`;
const THERE = `dawit${RUN}@gmail.com`;
const button = (page, name) => main(page).getByRole('button', { name, exact: true });
const filled = (text, values) => text.replace(/\{(\w+)\}/g, (_, name) => values[name] ?? `{${name}}`);
const shot = async (page, name, lang) => {
  await accessible(page, `${name} (${lang})`);
  await fits(page, `${name} (${lang})`);
  if (!shots) return;
  await page.screenshot({ path: `${shots}/google-${name}-phone-${lang}.png`, fullPage: true });
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.waitForTimeout(200);
  await page.screenshot({ path: `${shots}/google-${name}-desktop-${lang}.png`, fullPage: true });
  await page.setViewportSize(PHONE.viewport);
};
const withGoogle = (page) => main(page).getByRole('link', { name: en.google.continue, exact: true });
const signedOut = async (page) => {
  // What the page still asks would be asked without the cookies, and be refused.
  await page.waitForLoadState('networkidle');
  await page.goto('about:blank');
  await page.context().clearCookies();
};

const google = await playGoogle([{ email: NEW, name: 'Liya Bekele (DEMO)' }, { email: THERE, name: 'Dawit Alemu (DEMO)' }]);
const browser = await chromium.launch();
const phone = async (who, more = {}) => {
  const page = await (await browser.newContext({ ...PHONE, ...more })).newPage();
  page.setDefaultTimeout(15_000);
  watch(page, who);
  return page;
};
const choose = async (page, who) => {
  await page.getByRole('heading', { name: 'Choose an account' }).waitFor();
  await page.getByRole('link', { name: who }).tap();
};

try {
  const page = await phone('buyer');
  // The checkout sends whoever is signed out to the one page for signing in, and it knows the way back.
  await page.goto(`${BASE}/en/checkout`, { waitUntil: 'networkidle' });
  expect(page.url().includes('/en/sign-in?next='), 'the checkout did not ask to sign in');
  await shot(page, 'sign-in', 'en');
  await page.goto(`${BASE}/am/sign-in`, { waitUntil: 'networkidle' });
  await shot(page, 'sign-in', 'am');
  await page.goto(`${BASE}/en/checkout`, { waitUntil: 'networkidle' });
  await withGoogle(page).tap();
  await choose(page, NEW);
  await main(page).getByRole('heading', { name: en.google.chooseTitle }).waitFor();
  expect(!/code=|state=/.test(page.url()), `the code stays in the address: ${page.url()}`);
  expect((await main(page).innerText()).includes(NEW), 'the page does not say which account was chosen');
  expect((await caller(page)('GET', '/api/v1/me')).status === 401, 'signed in before anything was chosen');
  await shot(page, 'choosing', 'en');
  // The phone threw the page away, and the language is another one: the question is still there.
  await page.goto(`${BASE}/am/google`, { waitUntil: 'networkidle' });
  await main(page).getByRole('heading', { name: am.google.chooseTitle }).waitFor();
  await shot(page, 'choosing', 'am');
  await button(page, am.google.have).tap();
  await main(page).getByRole('heading', { name: am.google.haveTitle }).waitFor();
  await shot(page, 'have', 'am');
  await button(page, am.google.back).tap();
  await button(page, am.google.create).tap();
  await page.waitForURL((url) => url.pathname === '/en/checkout');
  const me = (await caller(page)('GET', '/api/v1/me')).body;
  expect(me.email === NEW && me.email_confirmed && me.google === NEW && me.only_google && !me.has_password, `the account: ${JSON.stringify(me)}`);
  await signedOut(page);
  await page.goto(`${BASE}/en/sign-in`, { waitUntil: 'networkidle' });
  await withGoogle(page).tap();
  await choose(page, NEW);
  await page.waitForURL((url) => url.pathname === '/en/orders');
  expect((await caller(page)('GET', '/api/v1/me')).body.id === me.id, 'another account');
  console.log('1 from the checkout to Google and back: asked first, in both languages, and the next time at once');

  // Its only way in.
  await page.goto(`${BASE}/en/account?show=security`, { waitUntil: 'networkidle' });
  expect((await main(page).innerText()).includes(NEW), 'the account page does not show Google');
  await shot(page, 'account', 'en');
  await main(page).getByRole('link', { name: en.google.manage }).tap();
  await main(page).locator('[data-only-google]').waitFor();
  expect(await button(page, en.google.takeOff).count() === 0, 'the only way in can be taken off');
  await shot(page, 'only-way', 'en');

  const other = await phone('there');
  await other.goto(`${BASE}/en`, { waitUntil: 'networkidle' });
  const made = await caller(other)('POST', '/api/v1/auth/email/register', { name: 'Dawit Alemu (DEMO)', email: THERE, password: PASSWORD, language: 'en' });
  expect(made.status === 201, `registering: ${made.status} ${JSON.stringify(made.body)}`);
  const his = (await caller(other)('GET', '/api/v1/me')).body.id;
  await signedOut(other);
  await other.goto(`${BASE}/en/sign-in`, { waitUntil: 'networkidle' });
  await withGoogle(other).tap();
  await choose(other, THERE);
  await main(other).getByRole('heading', { name: filled(en.google.oldTitle, { email: THERE }) }).waitFor();
  await shot(other, 'old-way', 'en');
  await other.goto(`${BASE}/am/google`, { waitUntil: 'networkidle' });
  await main(other).getByRole('heading', { name: filled(am.google.oldTitle, { email: THERE }) }).waitFor();
  await shot(other, 'old-way', 'am');
  await main(other).getByLabel(am.google.password).fill('not the password at all');
  await button(other, am.google.connect).tap();
  await main(other).getByText(am.apiErrors.email_password_invalid).first().waitFor();
  await main(other).getByLabel(am.google.password).fill(PASSWORD);
  await button(other, am.google.connect).tap();
  await other.waitForURL((url) => url.pathname.endsWith('/orders'));
  const now = (await caller(other)('GET', '/api/v1/me')).body;
  expect(now.id === his && now.google === THERE && now.email_confirmed && !now.only_google, `the account: ${JSON.stringify(now)}`);
  console.log('2 an address that nobody had confirmed: first the password once, then Google opens the same account');

  // Taken off, and connected again with the password in this very place.
  await other.goto(`${BASE}/en/google`, { waitUntil: 'networkidle' });
  await shot(other, 'connected', 'en');
  await button(other, en.google.takeOff).tap();
  await button(other, en.google.takeOffYes).tap();
  await main(other).getByText(en.google.takenOff).waitFor();
  await main(other).getByText(en.google.isNot).waitFor();
  await other.goto(`${BASE}/am/google`, { waitUntil: 'networkidle' });
  await shot(other, 'not-connected', 'am');
  await button(other, am.google.connectButton).tap();
  await choose(other, NEW);
  await main(other).getByText(am.google.why_in_use).waitFor();
  await shot(other, 'refused', 'am');
  await other.goto(`${BASE}/en/google`, { waitUntil: 'networkidle' });
  await button(other, en.google.connectButton).tap();
  await choose(other, THERE);
  await other.waitForURL((url) => url.pathname === '/en/account');
  await other.waitForLoadState('networkidle');
  expect((await main(other).innerText()).includes(`Google, ${THERE}`), 'the account page does not show it');
  console.log('3 taken off and connected again on the account page; what belongs to another account is refused');

  // Somebody sends their own code along: it opens nothing in this browser.
  const victim = await phone('victim');
  await victim.goto(`${BASE}/en/sign-in`, { waitUntil: 'networkidle' });
  await withGoogle(victim).tap();
  await victim.getByRole('link', { name: 'Cancel' }).tap();
  await main(victim).getByText(en.google.why_stopped).waitFor();
  await shot(victim, 'stopped', 'en');
  await signedOut(page);
  await page.goto(`${BASE}/en/sign-in`, { waitUntil: 'networkidle' });
  await withGoogle(page).tap();
  const sent = await page.getByRole('link', { name: NEW }).getAttribute('href');
  await victim.goto(sent, { waitUntil: 'networkidle' });
  await main(victim).getByText(en.google.why_expired).waitFor();
  expect((await caller(victim)('GET', '/api/v1/me')).status === 401, 'somebody else’s code signed this browser in');
  console.log('4 no at Google is no; and a code that somebody sent along opens nothing');

  const TIKTOK = 'Mozilla/5.0 (Linux; Android 13; TECNO BG6; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/120.0.0.0 Mobile Safari/537.36 BytedanceWebview/d8a21c6';
  const small = await phone('small', { userAgent: TIKTOK });
  for (const path of ['/am/sign-in', '/en/register']) {
    await small.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });
    expect(await main(small).locator('[data-google]').count() === 0, `${path} offers Google where Google refuses`);
  }
  await small.goto(`${BASE}/en/admin/sign-in`, { waitUntil: 'networkidle' });
  const staff = await phone('staff');
  await staff.goto(`${BASE}/en/admin/sign-in`, { waitUntil: 'networkidle' });
  expect(await staff.locator('[data-google]').count() === 0, 'staff are offered Google');
  await staff.goto(`${BASE}/en/register`, { waitUntil: 'networkidle' });
  expect(await main(staff).locator('[data-google]').count() === 1, 'the page for a new account does not offer it');
  await shot(staff, 'register', 'en');
  console.log('5 not in the small browsers of other apps, and never for staff');

  const state = await other.context().storageState();
  for (const path of ['/am/account', '/am/google', '/am/account?show=security']) {
    const weight = await weigh(browser, state, path);
    console.log(`  ${weightOf(weight)}`);
    expect(weight.all <= 210 && weight.script <= 170, `${weightOf(weight)} is too heavy`);
  }
  for (const path of ['/am/sign-in', '/am/register']) {
    const weight = await weigh(browser, undefined, path);
    console.log(`  ${weightOf(weight)}`);
    expect(weight.all <= 210 && weight.script <= 170, `${weightOf(weight)} is too heavy`);
  }
  expect(google.asked.every((q) => q.prompt === 'select_account' && q.redirect_uri === `${BASE}/google`), 'Google was asked in another way');
  // Asked whether somebody is signed in, twice, and the wrong password.
  nothingElseWentWrong([['buyer', 401], ['there', 401], ['victim', 401]]);
  console.log('google ok');
} finally {
  await browser.close();
  await google.close();
}
