// Links by email (D-122): confirming an email address, and choosing a new
// password with "Forgot password?", on a 360-pixel phone with a touch
// screen, in a real browser against a running API (8000) and web app (3000).
// The API needs the four email settings, all of them test-only values, and
// so does this journey:
//
//   MARKX_EMAIL_ADDRESS=... MARKX_EMAIL_SMTP_SERVER=localhost MARKX_EMAIL_SMTP_PORT=... \
//   MARKX_EMAIL_SMTP_PASSWORD=... node e2e/email-links.mjs [screenshot-folder]
//
// The journey is the mail server too: it starts the stand-in of the API's
// tests (tests/standins/smtp.py) on that port of this machine, which takes
// mail only encrypted and signed in, keeps every email and sends none on.
// Nothing leaves this machine. One worker pass (markx.worker --once) hands
// over the emails that are waiting, as the worker does all day on a server.
//
// 1. A new account, in English: MarkX says that it will send a link, and one
//    email arrives, in English and then in Amharic, with nothing in it that
//    the person typed. The address is "Not yet confirmed".
// 2. Signed out, they open the link: "sign in first". They do, and are back
//    on the page with the address on it; the link is out of the browser's
//    address by then. One button confirms it; the account page says so.
// 3. A second account, in Amharic: its email is in Amharic first. After three
//    links in an hour the page says so. The link, opened while the first
//    account is signed in, is refused in words, and in an account without an
//    address the page says what to do; after signing out and in to its own
//    account the same link confirms it.
// 4. "Forgot password?" offers email first. An address nobody has and the
//    first account's get exactly the same answer, and one email is sent.
//    Its link says whose account it is and chooses a new password: signed in
//    here, signed out on the other phone, the old password refused.
// 5. The same link again: refused in words, with the way to a new one, on the
//    page that was still open and when it is opened once more. A newer link
//    in the tab of the refused one works. Both pages without a link say what
//    to do.
// 6. While choosing: another account's link, opened in the same tab, never
//    stands under the first account's address, not for a moment; a password
//    that is too short is refused in words and the link stays good; without a
//    connection the page says so, and "Try again" goes on.
// 7. A form sent before the page's scripts run leaves nothing of what was
//    typed in the browser's address.
//
// Each run makes two new accounts, at example.com, and changes nothing else.
import { spawn, spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { checkAccessibility } from './a11y.mjs';
import { BRAND, BRAND_AM, TELEGRAM_IS_ON } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const BASE = process.env.MARKX_WEB_ORIGIN || 'http://localhost:3000';
const API = new URL('../../api/', import.meta.url);
const shots = process.argv[2];
const MAILBOX = Object.fromEntries(['ADDRESS', 'SMTP_SERVER', 'SMTP_PORT', 'SMTP_PASSWORD'].map((name) => {
  const value = process.env[`MARKX_EMAIL_${name}`];
  if (!value) throw new Error(`set MARKX_EMAIL_${name} to the test-only value the API was started with`);
  return [name, value];
}));
const digits = (n) => Array.from({ length: n }, () => randomInt(10)).join('');
const RUN = digits(8);
// Made for this run only: test values, never a real person's.
const FIRST = { email: `links.${RUN}@example.com`, name: `Journey Links ${RUN}`, password: `journey links ${digits(6)} ${digits(4)}` };
const SECOND = { email: `am.links.${RUN}@example.com`, name: `ጉዞ ${RUN}`, password: `journey am ${digits(6)} ${digits(4)}` };
const NEW_PASSWORD = `journey new ${digits(6)} ${digits(4)}`;
const PHONE = { viewport: { width: 360, height: 800 }, hasTouch: true, isMobile: true };
const LINK = /http[^\s"<>]+#[0-9a-f]{64}/g;

const errors = [];
// While a refusal is the point, the browser's own line about it is not an error.
let refusalExpected = false;

function expect(condition, message) {
  if (!condition) throw new Error(message);
}

/** MarkX counts by the hours of the clock. Where this journey asks until it is
 * refused, an hour with less than a minute and a half left is waited out first. */
async function enoughOfThisHour() {
  const left = 3600 - ((Date.now() / 1000) % 3600);
  if (left < 90) await new Promise((resolve) => setTimeout(resolve, (left + 1) * 1000));
}

function watch(page, who) {
  page.on('console', (m) => {
    if (m.type() !== 'error' || /_rsc=|404 \(Not Found\)/.test(m.text())) return;
    if (refusalExpected && /(400 \(Bad Request|401 \(Unauthorized|422 \(Unprocessable [A-Za-z]+|429 \(Too Many Requests)\)|net::ERR_FAILED/.test(m.text())) return;
    errors.push(`${who}: ${m.text().slice(0, 160)}`);
  });
  page.on('pageerror', (e) => errors.push(`${who}: ${e.message.slice(0, 160)}`));
}

async function fits(page, label) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide <= 0, `${label} is ${wide}px wider than the screen`);
}

/** The page's accessibility, its width and, when asked for, its picture. */
async function look(page, label, name) {
  await checkAccessibility(page, label);
  await fits(page, label);
  if (shots) await page.screenshot({ path: `${shots}/email-links-${name}.png`, fullPage: true });
}

// -- the mail server and the worker

const folder = mkdtempSync(join(tmpdir(), 'markx-mail-'));
const certificate = join(folder, 'certificate.pem');
const inbox = join(folder, 'taken');
writeFileSync(join(folder, 'password'), MAILBOX.SMTP_PASSWORD);
const mailServer = spawn('uv', ['run', 'python', 'tests/standins/smtp.py', '--listen', `127.0.0.1:${MAILBOX.SMTP_PORT}`,
  '--address', MAILBOX.ADDRESS, '--password-file', join(folder, 'password'), '--certificate-dir', folder, '--mail-dir', inbox],
{ cwd: API, stdio: ['ignore', 'pipe', 'inherit'] });

async function mailServerReady() {
  let said = '';
  await new Promise((resolve, reject) => {
    mailServer.stdout.on('data', (chunk) => {
      said += chunk;
      if (said.includes('mail stand-in on')) resolve();
    });
    mailServer.on('exit', (code) => reject(new Error(`the stand-in mail server stopped (${code}): ${said}`)));
    setTimeout(() => reject(new Error('the stand-in mail server did not start')), 60_000).unref();
  });
}

const emails = () => {
  try {
    return readdirSync(inbox).filter((name) => name.endsWith('.eml')).sort();
  } catch {
    return []; // no email yet
  }
};

/** Read an email as a mail program does: its headers, its text and its HTML. */
function read(name) {
  const script = [
    'import json, sys',
    'from email import message_from_bytes, policy',
    'm = message_from_bytes(open(sys.argv[1], "rb").read(), policy=policy.default)',
    'part = lambda kind: m.get_body((kind,)).get_content()',
    'print(json.dumps({"from": str(m["From"]), "to": str(m["To"]), "subject": str(m["Subject"]), "text": part("plain"), "html": part("html")}))',
  ].join('\n');
  const done = spawnSync('uv', ['run', 'python', '-c', script, join(inbox, name)], { cwd: API, encoding: 'utf8' });
  expect(done.status === 0, `the email could not be read: ${done.stderr.slice(-400)}`);
  return JSON.parse(done.stdout);
}

/** One worker pass; the emails it handed over. */
function deliver() {
  const before = new Set(emails());
  const worker = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], {
    cwd: API, encoding: 'utf8', env: { ...process.env, SSL_CERT_FILE: certificate },
  });
  expect(worker.status === 0, `the worker pass failed: ${`${worker.stdout}${worker.stderr}`.slice(-600)}`);
  return emails().filter((name) => !before.has(name)).map(read);
}

/** The one email this worker pass sent, checked: who it is from and to, both
 * languages, `lang` first, and nothing the person typed. The link of `lang`. */
function theEmail(person, lang, subjects) {
  const sent = deliver();
  expect(sent.length === 1, `${sent.length} emails were sent: ${sent.map((m) => `${m.to} ${m.subject}`).join('; ')}`);
  const [mail] = sent;
  expect(mail.to === person.email && mail.from.includes(`<${MAILBOX.ADDRESS}>`) && mail.from.includes(`${BRAND}`), `from ${mail.from} to ${mail.to}`);
  const order = lang === 'am' ? ['am', 'en'] : ['en', 'am'];
  expect(mail.subject === `${BRAND}: ${order.map((code) => subjects[code]).join(' / ')}`, `subject: ${mail.subject}`);
  expect(!mail.text.includes(person.name) && !mail.html.includes(person.name), 'the email holds the name the person typed');
  expect(mail.text.includes(`${BRAND} never asks for your password by email.`) && mail.text.includes('በኢሜይል ፈጽሞ አይጠይቅም'), `the email does not say what ${BRAND} never asks for`);
  const links = mail.text.match(LINK) ?? [];
  expect(links.length === 2 && links.every((link, i) => link.startsWith(`${BASE}/${order[i]}/`)), `links: ${links.length}`);
  expect(new Set(links.map((link) => link.split('#')[1])).size === 1, 'the two languages have different links');
  expect(new Set(mail.html.match(LINK)).size === 2 && links.every((link) => mail.html.includes(link)), 'the HTML has other links than the text');
  return { ...mail, link: links[0] };
}

/** The one email this worker pass sent says that the password was changed
 * (D-130): to its owner, in both languages, naming nobody, with no link that
 * opens anything by itself. */
function thePasswordNotice(person) {
  const sent = deliver();
  expect(sent.length === 1, `${sent.length} emails were sent: ${sent.map((m) => `${m.to} ${m.subject}`).join('; ')}`);
  const [mail] = sent;
  expect(mail.to === person.email && mail.subject.includes('Your password was changed') && mail.subject.includes('የይለፍ ቃልዎ ተቀይሯል'), `the notice: ${mail.to} ${mail.subject}`);
  expect(!mail.text.includes(person.name) && !mail.html.includes(person.name) && !LINK.test(mail.text), 'the notice names somebody or holds a one-time link');
  expect(mail.text.includes('If it was not you') && mail.text.includes('እርስዎ ካልሆኑ'), 'the notice does not say what to do');
}

// -- what a person does

const signInForm = (page) => page.locator('form', { has: page.locator('input[autocomplete=current-password]') });
const token = (link) => link.split('#')[1];

async function register(page, person, lang, words) {
  await page.goto(`${BASE}/${lang}/register`);
  await page.getByText(words.note).waitFor();
  await look(page, `register, a link will come (${lang})`, `register-${lang}`);
  await page.locator('input[name=name]').fill(person.name);
  await page.locator('input[name=email]').fill(person.email);
  await page.locator('input[name=password]').fill(person.password);
  await page.getByRole('button', { name: words.create, exact: true }).tap();
  await page.waitForURL(`${BASE}/${lang}/account`, { timeout: 20_000 });
}

async function signOut(page, name) {
  const answered = page.waitForResponse((r) => r.url().endsWith('/api/v1/auth/sign-out'));
  await page.getByRole('button', { name, exact: true }).tap();
  expect((await answered).ok(), 'signing out was refused');
}

async function signIn(page, person, password, button) {
  const form = signInForm(page);
  await form.locator('input[name=email]').fill(person.email);
  await form.locator('input[name=password]').fill(password);
  await form.getByRole('button', { name: button }).tap();
}

/** Press a button that asks for an email; the API's answer. */
async function press(page, button, path) {
  const answered = page.waitForResponse((r) => r.url().endsWith(path));
  await button.tap();
  return answered;
}

/** Sign in with a phone number, as an account that has no email address. */
async function signInByCode(page, lang) {
  const phone = `09${digits(8)}`;
  await page.goto(`${BASE}/${lang}/sign-in`);
  const post = (path, data) => page.request.post(`${BASE}${path}`, { data, headers: { 'X-MarkX-Client': 'web' } });
  expect((await post('/api/v1/auth/otp/request', { phone, language: lang })).ok(), 'no code by SMS');
  const texts = await (await page.request.get(`${BASE}/api/v1/dev/sms-inbox?phone=${phone}`)).json();
  expect((await post('/api/v1/auth/otp/verify', { phone, code: texts.at(-1).text.match(/\b\d{6}\b/)[0] })).ok(), 'the code was refused');
}

/** The link's token is nowhere in what the browser shows as the address. */
async function linkPutAway(page, link) {
  await page.waitForFunction(() => !window.location.hash);
  expect(!page.url().includes(token(link)), 'the link is still in the browser\'s address');
}

const me = async (page) => (await page.request.get(`${BASE}/api/v1/me`)).json();

const CONFIRM = { en: 'Confirm your email address', am: 'የኢሜይል አድራሻዎን ያረጋግጡ' };
const RESET = { en: 'Choose a new password', am: 'አዲስ የይለፍ ቃል ይምረጡ' };
const REFUSED = {
  en: 'This link does not work: it was used already, it has expired, or it is for another account. Ask for a new one.',
  am: 'ይህ ሊንክ አይሠራም፦ አስቀድሞ ጥቅም ላይ ውሏል፣ ጊዜው አልፏል፣ ወይም የሌላ መለያ ነው። አዲስ ይጠይቁ።',
};

const browser = await chromium.launch();
try {
  await mailServerReady();
  const context = await browser.newContext(PHONE);
  const page = await context.newPage();
  watch(page, 'email links');
  const offer = await (await page.request.get(`${BASE}/api/v1/auth/email`)).json();
  expect(offer.on === true, `this server sends no email: ${JSON.stringify(offer)}`);
  // Emails the journeys before this one left waiting would be sent now.
  expect(deliver().length === 0, 'an email was waiting from before email was switched on');

  // 1. A new account; the link comes by itself.
  await register(page, FIRST, 'en', { note: `${BRAND} emails you a link to confirm your address.`, create: 'Create account' });
  const ways = page.locator('section#sign-in-ways');
  await ways.getByText('Not yet confirmed', { exact: true }).waitFor();
  await ways.getByRole('button', { name: 'Email me the link', exact: true }).waitFor();
  expect(await page.getByText(`${BRAND} cannot send email yet`).count() === 0, `the account page says that ${BRAND} cannot send email`);
  await look(page, 'account, a link is on its way (en)', 'account');
  const confirm = theEmail(FIRST, 'en', CONFIRM);
  expect(new URL(confirm.link).pathname === '/en/confirm-email', confirm.link.split('#')[0]);
  if (shots) {
    const paper = await browser.newPage({ viewport: { width: 360, height: 800 } });
    await paper.setContent(confirm.html);
    await paper.screenshot({ path: `${shots}/email-links-the-email.png`, fullPage: true });
    await paper.close();
  }
  console.log('1 an account made: the address "Not yet confirmed", and one email with the link, in English and Amharic, with nothing the person typed');

  // 2. The link, opened signed out: sign in first, then one button.
  await signOut(page, 'Sign out');
  await page.waitForURL(`${BASE}/en`);
  await page.goto(confirm.link);
  await page.getByText('Sign in first, to the account that has this email address.').waitFor();
  await linkPutAway(page, confirm.link);
  await look(page, 'confirm your address, signed out (en)', 'confirm-sign-in-first');
  await page.locator('[data-sign-in-first]').getByRole('link', { name: 'Sign in', exact: true }).tap();
  await page.waitForURL(/\/en\/sign-in\?next=/);
  await signIn(page, FIRST, FIRST.password, 'Continue with email');
  await page.waitForURL(`${BASE}/en/confirm-email`, { timeout: 20_000 });
  await page.getByText(`Press the button to confirm that ${FIRST.email} is your address.`).waitFor();
  // Opening the link did not confirm it: mail programs open links on their own.
  expect((await me(page)).email_confirmed === false, 'the address was confirmed by opening the link');
  await look(page, 'confirm your address, signed in (en)', 'confirm');
  await page.getByRole('button', { name: 'Confirm my address', exact: true }).tap();
  await page.locator('[data-email-confirmed]').getByText('Your email address is confirmed.').waitFor();
  await page.locator('[data-email-confirmed]').getByText(`If you ever forget your password, ${BRAND} can email you a link`).waitFor();
  await look(page, 'your address is confirmed (en)', 'confirmed');
  await page.getByRole('link', { name: 'Go to your account page' }).tap();
  await page.waitForURL(/\/en\/account/);
  await ways.getByText('Confirmed', { exact: true }).waitFor();
  await ways.getByText(`Forgot it? ${BRAND} can email you a link to choose a new one:`).waitFor();
  expect(await ways.getByRole('button', { name: 'Email me the link', exact: true }).count() === 0, 'a confirmed address is still offered a link');
  await look(page, 'account, the address confirmed (en)', 'account-confirmed');
  const first = await me(page);
  expect(first.email_confirmed === true, 'the account page says confirmed, the API does not');
  // Opened again by its owner, the used link says so, rather than looking broken.
  await page.goto(confirm.link);
  await page.getByRole('button', { name: 'Confirm my address', exact: true }).tap();
  await page.locator('[data-email-confirmed]').getByText('Your email address is confirmed.').waitFor();
  console.log('2 the link, opened signed out: sign in first, back to it, one button, "Confirmed"; its token left the browser\'s address at once');

  // 3. A second account, in Amharic, and the first account's session.
  const otherPhone = await browser.newContext(PHONE);
  const amharic = await otherPhone.newPage();
  watch(amharic, 'the second account');
  await enoughOfThisHour();
  await register(amharic, SECOND, 'am', { note: `አድራሻዎን የሚያረጋግጡበትን ሊንክ ${BRAND_AM} በኢሜይል ይልክልዎታል።`, create: 'መለያ ፍጠር' });
  await amharic.locator('section#sign-in-ways').getByText('ገና አልተረጋገጠም', { exact: true }).waitFor();
  await look(amharic, 'account, a link is on its way (am)', 'account-am');
  // The button sends another one: the newest link is the one that works.
  const earlier = theEmail(SECOND, 'am', CONFIRM);
  const another = amharic.getByRole('button', { name: 'ሊንኩን በኢሜይል ላክልኝ', exact: true });
  await press(amharic, another, '/api/v1/me/email/confirmation');
  await amharic.getByText('ሊንኩ ወደ አድራሻዎ እየተላከ ነው።').waitFor();
  await amharic.getByText('የሚሠራው አንድ ጊዜ ብቻ፣ ለ24 ሰዓት ነው።').waitFor();
  await look(amharic, 'account, another link asked for (am)', 'account-asked-am');
  const theirs = theEmail(SECOND, 'am', CONFIRM);
  expect(token(theirs.link) !== token(earlier.link), 'the second email has the first one\'s link');
  // Three in an hour, then no more: the page says so (P-122-4).
  expect((await press(amharic, another, '/api/v1/me/email/confirmation')).status() === 202, 'the third link of the hour was refused');
  theEmail(SECOND, 'am', CONFIRM);
  refusalExpected = true;
  expect((await press(amharic, another, '/api/v1/me/email/confirmation')).status() === 429, 'a fourth link in one hour');
  await amharic.getByText('በዚህ የኢሜይል አድራሻ ብዙ ሊንኮች አስቀድመው ተጠይቀዋል።').waitFor();
  refusalExpected = false;
  await look(amharic, 'account, too many links asked for (am)', 'account-paused-am');
  await signOut(amharic, 'ውጣ');
  await amharic.waitForURL(`${BASE}/am`);
  // On the first account's phone: not its link.
  await page.goto(theirs.link);
  await page.getByText(`${FIRST.email} የእርስዎ አድራሻ መሆኑን ለማረጋገጥ ቁልፉን ይጫኑ።`).waitFor();
  refusalExpected = true;
  await page.getByRole('button', { name: 'አድራሻዬን አረጋግጥ', exact: true }).tap();
  await page.getByText(REFUSED.am).waitFor();
  refusalExpected = false;
  await look(page, 'another account\'s link refused (am)', 'confirm-refused-am');
  // The same link is kept through signing out and in to its own account.
  await signOut(page, 'ውጣ');
  await page.waitForURL(`${BASE}/am/confirm-email`);
  await page.locator('[data-sign-in-first]').waitFor();
  await linkPutAway(page, theirs.link);
  await look(page, 'confirm your address, signed out (am)', 'confirm-sign-in-first-am');
  await page.locator('[data-sign-in-first]').getByRole('link', { name: 'ይግቡ', exact: true }).tap();
  await page.waitForURL(/\/am\/sign-in\?next=/);
  await signIn(page, SECOND, SECOND.password, 'በኢሜይል ቀጥል');
  await page.waitForURL(`${BASE}/am/confirm-email`, { timeout: 20_000 });
  await page.getByText(`${SECOND.email} የእርስዎ አድራሻ መሆኑን ለማረጋገጥ ቁልፉን ይጫኑ።`).waitFor();
  await page.getByRole('button', { name: 'አድራሻዬን አረጋግጥ', exact: true }).tap();
  await page.getByText('የኢሜይል አድራሻዎ ተረጋግጧል።').waitFor();
  await look(page, 'your address is confirmed (am)', 'confirmed-am');
  expect((await me(page)).email === SECOND.email && (await me(page)).email_confirmed === true, 'the second account is not confirmed');
  await otherPhone.close();
  // Opened in an account that has no address at all.
  for (const [lang, says, out] of [
    ['en', 'The account you are signed in to has no email address.', 'Sign out'],
    ['am', 'የገቡበት መለያ የኢሜይል አድራሻ የለውም።', 'ውጣ'],
  ]) {
    const phoneOnly = await browser.newContext(PHONE);
    const withoutAddress = await phoneOnly.newPage();
    watch(withoutAddress, 'an account without an address');
    await signInByCode(withoutAddress, lang);
    await withoutAddress.goto(theirs.link.replace('/am/', `/${lang}/`));
    await withoutAddress.locator('[data-other-account]').getByText(says).waitFor();
    await look(withoutAddress, `confirm, an account without an address (${lang})`, `confirm-no-address-${lang}`);
    await signOut(withoutAddress, out);
    await withoutAddress.locator('[data-sign-in-first]').waitFor();
    await linkPutAway(withoutAddress, theirs.link);
    await phoneOnly.close();
  }
  console.log('3 a second account in Amharic: three links in an hour and no more; its link refused in another account, then, kept through signing out and in, it confirms its own');

  // 4. "Forgot password?" by email. The first account is also open elsewhere.
  const elsewhereContext = await browser.newContext(PHONE);
  const elsewhere = await elsewhereContext.newPage();
  watch(elsewhere, 'the other phone');
  await elsewhere.goto(`${BASE}/en/sign-in`);
  await signIn(elsewhere, FIRST, FIRST.password, 'Continue with email');
  await elsewhere.waitForURL(`${BASE}/en/orders`, { timeout: 20_000 });
  const lostContext = await browser.newContext(PHONE);
  const lost = await lostContext.newPage();
  watch(lost, 'forgot password');
  await lost.goto(`${BASE}/en/sign-in`);
  await lost.getByRole('link', { name: 'Forgot password?' }).tap();
  await lost.waitForURL(`${BASE}/en/forgot-password`);
  for (const name of TELEGRAM_IS_ON ? ['1. By email', '2. With Telegram', `3. With ${BRAND} support`] : ['1. By email', `2. With ${BRAND} support`]) await lost.getByRole('heading', { name, exact: true }).waitFor();
  // How long a link works is said before anyone asks, from the setting.
  await lost.getByText('The link works once, for 30 minutes.').waitFor();
  await look(lost, 'forgot password, by email first (en)', 'forgot');
  const byEmail = lost.locator('section[aria-labelledby=way-email]');
  const answer = async (email) => {
    await byEmail.locator('input[name=email]').fill(email);
    const answered = lost.waitForResponse((r) => r.url().endsWith('/api/v1/auth/email/forgot'));
    await byEmail.getByRole('button', { name: 'Email me a link', exact: true }).tap();
    const response = await answered;
    await byEmail.locator('[data-link-asked]').waitFor();
    return { status: response.status(), body: await response.text(), words: (await byEmail.locator('[data-link-asked]').innerText()).trim() };
  };
  await enoughOfThisHour();
  const nobody = await answer(`nobody.${RUN}@example.com`);
  const known = await answer(FIRST.email.toUpperCase());
  expect(nobody.status === 202 && JSON.stringify(nobody) === JSON.stringify(known), `another answer for an address with an account: ${JSON.stringify({ nobody, known })}`);
  expect(known.words.includes('The link works once, for 30 minutes.'), `the answer to a request: ${known.words}`);
  await look(lost, 'forgot password, a link asked for (en)', 'forgot-asked');
  // Too often for one address: said in words, for an address nobody has too.
  for (let i = 0; i < 2; i++) await answer(`nobody.${RUN}@example.com`);
  refusalExpected = true;
  await byEmail.locator('input[name=email]').fill(`nobody.${RUN}@example.com`);
  const refused = await press(lost, byEmail.getByRole('button', { name: 'Email me a link', exact: true }), '/api/v1/auth/email/forgot');
  expect(refused.status() === 429, `a fourth link in one hour: ${refused.status()}`);
  await byEmail.getByText('Several links were already asked for with this email address.').waitFor();
  refusalExpected = false;
  await look(lost, 'forgot password, too many links asked for (en)', 'forgot-paused');
  const reset = theEmail(FIRST, 'en', RESET);
  expect(new URL(reset.link).pathname === '/en/reset-password', reset.link.split('#')[0]);
  await lost.goto(reset.link);
  await lost.locator('input[name=new_password]').waitFor();
  await linkPutAway(lost, reset.link);
  // Whose account it is, before a password is typed; not the whole address.
  await lost.getByText(`This link chooses a new password for the ${BRAND} account with the address l…@example.com.`).waitFor();
  expect((await me(elsewhere)).id === first.id, 'opening the link signed the other phone out');
  await look(lost, 'choose a new password (en)', 'reset');
  // The same link, open in a second tab as well.
  const stillOpen = await lostContext.newPage();
  watch(stillOpen, 'the link in a second tab');
  await stillOpen.goto(reset.link);
  await stillOpen.locator('input[name=new_password]').waitFor();
  await lost.locator('input[name=new_password]').fill(NEW_PASSWORD);
  await lost.getByRole('button', { name: 'Save new password and sign in', exact: true }).tap();
  await lost.waitForURL(/\/en\/account/, { timeout: 20_000 });
  const back = await me(lost);
  expect(back.id === first.id && back.sign_in_method === 'email_link', `signed in as ${back.id} with ${back.sign_in_method}`);
  await look(lost, 'account, after a new password (en)', 'account-after-reset');
  thePasswordNotice(FIRST);
  expect((await elsewhere.request.get(`${BASE}/api/v1/me`)).status() === 401, 'the other phone is still signed in');
  await elsewhere.goto(`${BASE}/en/sign-in`);
  refusalExpected = true;
  await signIn(elsewhere, FIRST, FIRST.password, 'Continue with email');
  await elsewhere.getByText('That email address or password is not right.').waitFor();
  refusalExpected = false;
  await signIn(elsewhere, FIRST, NEW_PASSWORD, 'Continue with email');
  await elsewhere.waitForURL(`${BASE}/en/orders`, { timeout: 20_000 });
  await elsewhereContext.close();
  console.log('4 "Forgot password?": the same answer for an address nobody has; one email; a new password signs in here and out everywhere else, and the old one is refused');

  // 5. The same link again: first where it was still open, ...
  refusalExpected = true;
  await stillOpen.locator('input[name=new_password]').fill(`${NEW_PASSWORD} two`);
  await stillOpen.getByRole('button', { name: 'Save new password and sign in', exact: true }).tap();
  await stillOpen.getByText(REFUSED.en).waitFor();
  await stillOpen.getByRole('link', { name: 'Ask for a new link', exact: true }).waitFor();
  await look(stillOpen, 'a used link refused (en)', 'reset-refused');
  // ... then opened once more, in Amharic: refused before anything is typed.
  await lost.goto(reset.link.replace('/en/', '/am/'));
  await lost.getByText(REFUSED.am).waitFor();
  expect(await lost.locator('input[name=new_password]').count() === 0, 'a used link still asks for a password');
  refusalExpected = false;
  await look(lost, 'a used link refused (am)', 'reset-refused-am');
  await lost.getByRole('link', { name: 'አዲስ ሊንክ ጠይቅ', exact: true }).tap();
  await lost.waitForURL(`${BASE}/am/forgot-password`);
  await lost.getByRole('heading', { name: '1. በኢሜይል', exact: true }).waitFor();
  await lost.getByText('ሊንኩ የሚሠራው አንድ ጊዜ ብቻ፣ ለ30 ደቂቃ ነው።').waitFor();
  await look(lost, 'forgot password, by email first (am)', 'forgot-am');
  // A newer link, its address copied into the tab of the refused one: only the
  // part behind the "#" differs, so the browser does not load the page again.
  await byEmail.locator('input[name=email]').fill(FIRST.email);
  await press(lost, byEmail.getByRole('button', { name: 'ሊንክ በኢሜይል ላክልኝ', exact: true }), '/api/v1/auth/email/forgot');
  await byEmail.locator('[data-link-asked]').waitFor();
  const newer = theEmail(FIRST, 'am', RESET);
  await stillOpen.evaluate((hash) => { window.location.hash = hash; }, new URL(newer.link).hash);
  await stillOpen.locator('input[name=new_password]').waitFor();
  expect(await stillOpen.getByText(REFUSED.en).count() === 0, 'the newer link is still called dead');
  await linkPutAway(stillOpen, newer.link);
  await lost.goto(newer.link);
  await lost.getByText(`ይህ ሊንክ አድራሻው l…@example.com ለሆነ የ${BRAND_AM} መለያ አዲስ የይለፍ ቃል የሚመረጥበት ነው።`).waitFor();
  await look(lost, 'choose a new password (am)', 'reset-am');
  for (const [lang, path] of [['en', 'reset-password'], ['am', 'reset-password'], ['en', 'confirm-email'], ['am', 'confirm-email']]) {
    // A new visitor: nothing is kept from the links above.
    const fresh = await browser.newContext(PHONE);
    const empty = await fresh.newPage();
    watch(empty, `no link, ${path}`);
    await empty.goto(`${BASE}/${lang}/${path}`);
    await empty.locator('[data-no-link]').waitFor();
    await look(empty, `${path}, without a link (${lang})`, `${path}-no-link-${lang}`);
    await fresh.close();
  }
  expect(deliver().length === 0, 'another email was sent');
  console.log('5 the used link is refused in words, with the way to a new one, and a newer one in the same tab works; both pages say what to do without a link, in English and Amharic');

  // 6. What can go wrong while choosing. Another account's link in the tab
  // where the first account's form is open, while the answer about it is
  // still on its way: nobody chooses a password under the wrong address.
  await lost.goto(`${BASE}/en/forgot-password`);
  await answer(SECOND.email);
  const second = theEmail(SECOND, 'en', RESET);
  const check = '**/api/v1/auth/email/reset/check';
  let letGo;
  const held = new Promise((resolve) => { letGo = resolve; });
  await stillOpen.route(check, async (route) => {
    await held;
    await route.continue();
  });
  await stillOpen.getByText(`the ${BRAND} account with the address l…@example.com.`).waitFor();
  await stillOpen.evaluate((hash) => { window.location.hash = hash; }, new URL(second.link).hash);
  await stillOpen.getByText('One moment…', { exact: true }).waitFor();
  expect(await stillOpen.getByText('l…@example.com').count() === 0, 'the first account\'s address stands there for the second one\'s link');
  expect(await stillOpen.locator('input[name=new_password]').count() === 0, 'a password is asked for before it is known whose it is');
  letGo();
  await stillOpen.getByText(`the ${BRAND} account with the address a…@example.com.`).waitFor();
  await stillOpen.unroute(check);
  // A password that is too short: said in words, and the link stays good.
  refusalExpected = true;
  await stillOpen.locator('input[name=new_password]').fill('short');
  await stillOpen.getByRole('button', { name: 'Save new password and sign in', exact: true }).tap();
  await stillOpen.locator('main form [role=alert]').getByText(/^Use at least \d+ characters for your password\.$/).waitFor();
  await look(stillOpen, 'choose a new password, too short a one (en)', 'reset-too-short');
  // The connection is gone when the link is opened, and then it is back.
  await lost.route(check, (route) => route.abort());
  await lost.goto(second.link.replace('/en/', '/am/'));
  await lost.locator('main [role=alert]').getByText('ግንኙነት የለም።').waitFor();
  expect(await lost.locator('input[name=new_password]').count() === 0, 'a password is asked for without knowing whose it is');
  await look(lost, 'choose a new password, no connection (am)', 'reset-no-connection-am');
  await lost.unroute(check);
  refusalExpected = false;
  await lost.locator('main [data-retry]').tap();
  await lost.getByText(`አድራሻው a…@example.com ለሆነ የ${BRAND_AM} መለያ`).waitFor();
  await lost.locator('input[name=new_password]').fill(`${SECOND.password} new`);
  await lost.getByRole('button', { name: 'አዲሱን የይለፍ ቃል አስቀምጥ እና ግባ', exact: true }).tap();
  await lost.waitForURL(/\/am\/account/, { timeout: 20_000 });
  expect((await me(lost)).email === SECOND.email, 'signed in to another account than the link\'s');
  thePasswordNotice(SECOND);
  console.log('6 another account\'s link in the same tab never stands under the first one\'s address; too short a password and a lost connection are said in words, and the link stays good');

  // 7. Sent by the browser itself, before any script ran: nothing typed is in
  // the address, where the phone would keep it.
  const early = await browser.newContext({ ...PHONE, javaScriptEnabled: false });
  const slow = await early.newPage();
  for (const [path, index] of [['sign-in', 0], ['register', 0], ['forgot-password', 0], ['forgot-password', 1]]) {
    await slow.goto(`${BASE}/en/${path}`);
    const form = slow.locator('main form[method=post]').nth(index);
    for (const field of await form.locator('input').all()) {
      await field.fill(await field.getAttribute('type') === 'email' ? 'typed-too-early@example.com' : 'typed-too-early');
    }
    await Promise.all([slow.waitForEvent('framenavigated'), form.locator('button[type=submit]').tap()]);
    await slow.waitForLoadState();
    expect(slow.url() === `${BASE}/en/${path}`, `/en/${path}: what was typed is in the address`);
    expect(await slow.getByRole('heading', { level: 1 }).count() === 1, `/en/${path}: no page after a form that was sent too early`);
  }
  await early.close();
  console.log('7 a form sent before the scripts run loads its page again and leaves nothing typed in the address');

  console.log('console errors:', errors.length ? errors : 'none');
  if (errors.length) process.exitCode = 1;
  else console.log('email links journey: passed');
} finally {
  await browser.close();
  mailServer.removeAllListeners('exit');
  mailServer.kill();
  rmSync(folder, { recursive: true, force: true });
}
