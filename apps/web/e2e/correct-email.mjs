// An email address that is not confirmed yet is corrected on the account page
// (F-38, option b, decided by the founder; D-128), on a 360-pixel phone with a
// touch screen, in a real browser against a running API (8000) and web app
// (3000). The API needs the four TEST-ONLY email settings, and so does this
// journey, which plays the mail server itself (mail.mjs; nothing leaves this
// machine):
//
//   MARKX_EMAIL_ADDRESS=... MARKX_EMAIL_SMTP_SERVER=localhost MARKX_EMAIL_SMTP_PORT=... \
//   MARKX_EMAIL_SMTP_PASSWORD=... node e2e/correct-email.mjs [screenshot-folder]
//
// 1. Somebody made an account with a mistyped address; the link went to a
//    stranger's inbox. On the account page they correct it: with a wrong
//    password nothing happens; with the right one a link goes to the new
//    address alone, the page says what it waits for, and the old link has
//    ended. English and Amharic.
// 2. Until the new link is opened they sign in with the old address, and
//    nobody can with the new one.
// 3. They open the link: the page names the new address, one button confirms
//    it, and the account has it. Nothing can be corrected any more, and a
//    message says what happened.
// 4. Somebody else corrects theirs to an address that has an account: they
//    read the very same words, no email goes out, and nothing is told.
//
// Each run makes three new accounts, at example.com, and changes nothing else.
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { playMailServer } from './mail.mjs';
import { accessible, BASE, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, readOut, watch } from './phone.mjs';
import { BRAND } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const RUN = `${randomInt(1e7, 1e8)}`;
const PASSWORD = `journey correct ${randomInt(1e5, 1e6)}`;
const TYPO = `sara.${RUN}@exmaple.com`;
const RIGHT = `sara.${RUN}@example.com`;
const SENT = `If no other ${BRAND} account has this address, a link is on its way to it. It works once, for 24 hours. Look in the inbox and in the spam folder.`;
const button = (part, name) => part.getByRole('button', { name, exact: true });
const shot = (page, name) => (shots ? page.screenshot({ path: `${shots}/correct-email-${name}.png`, fullPage: true }) : null);

const browser = await chromium.launch();
const mail = await playMailServer();
try {
  /** A new account, as the page for it makes one; the page then shows how it signs in. */
  const registered = async (who, email) => {
    const page = await (await browser.newContext(PHONE)).newPage();
    watch(page, who);
    await page.goto(`${BASE}/en/register`);
    const made = await caller(page)('POST', '/api/v1/auth/email/register', { name: 'Sara (DEMO)', email, password: PASSWORD, language: 'en' });
    expect(made.status === 201, `an account with ${email}: ${made.status}`);
    await page.goto(`${BASE}/en/account?show=security`, { waitUntil: 'networkidle' });
    return page;
  };
  const signsIn = async (email) => {
    const page = await (await browser.newContext(PHONE)).newPage();
    await page.goto(`${BASE}/en/sign-in`);
    const { status } = await caller(page)('POST', '/api/v1/auth/email/sign-in', { email, password: PASSWORD });
    await page.context().close();
    return status === 200;
  };
  const ways = (page) => main(page).locator('section#sign-in-ways');
  const correct = async (page, email, password) => {
    const fold = ways(page).locator('[data-correct-email]');
    if (!(await fold.evaluate((one) => one.open))) await fold.locator('summary').tap();
    await fold.getByLabel('The right email address').fill(email);
    await fold.getByLabel('Password').fill(password);
    await button(fold, 'Email the link there').tap();
    return fold;
  };
  mail.deliver(); // what the journeys before this one left waiting

  // 1. The mistake, and its correction.
  const page = await registered('sara', TYPO);
  const [first] = mail.deliver();
  expect(first?.to === TYPO && first.link, `the first link went to ${first?.to}`);
  await ways(page).getByText('Not yet confirmed', { exact: true }).waitFor();
  const fold = await correct(page, RIGHT, 'not my password');
  await fold.getByRole('alert').filter({ hasText: 'Your current password is not right.' }).waitFor();
  expect(mail.deliver().length === 0 && await ways(page).locator('[data-new-email]').count() === 0, 'a wrong password changed something');
  await accessible(page, 'the account, correcting an address, a wrong password (en)');
  await correct(page, `  ${RIGHT.toUpperCase()} `, PASSWORD);
  await readOut(page, SENT, 'after an address was corrected');
  await ways(page).locator('[data-new-email]').getByText(`Waiting for ${RIGHT}: it becomes your address when you open the link`, { exact: false }).waitFor();
  await ways(page).getByText(TYPO, { exact: false }).first().waitFor();
  await accessible(page, 'the account, an address corrected (en)');
  await fits(page, 'the account, an address corrected (en)');
  await shot(page, 'waiting-en');
  const sent = mail.deliver();
  expect(sent.length === 1 && sent[0].to === RIGHT && sent[0].link, `after the correction emails went to: ${sent.map(({ to }) => to).join(', ')}`);
  // Its reader is told where to sign in, and not with which address: nobody has shown yet whose inbox it is.
  expect(sent[0].text.includes('sign in with the one you used until now') && sent[0].text.includes('እስካሁን በተጠቀሙበት አድራሻ ይግቡ') && !sent[0].text.includes(TYPO), `the email says: ${sent[0].text}`);
  // Asked for again, the link goes to the corrected address, and the words are the same.
  await button(ways(page), 'Email me the link').tap();
  await readOut(page, SENT, 'after the link was asked for again');
  const again = mail.deliver();
  expect(again.length === 1 && again[0].to === RIGHT, `asked for again, emails went to: ${again.map(({ to }) => to).join(', ')}`);
  await page.goto(`${BASE}/am/account?show=security`);
  await ways(page).locator('[data-new-email]').getByText(`${RIGHT} እየተጠበቀ ነው፦`, { exact: false }).waitFor();
  await ways(page).locator('[data-correct-email] summary').tap();
  await ways(page).getByLabel('ትክክለኛው የኢሜይል አድራሻ').waitFor();
  await accessible(page, 'the account, an address corrected (am)');
  await fits(page, 'the account, an address corrected (am)');
  await shot(page, 'waiting-am');
  await letters(page, 2);
  await fits(page, 'the account, an address corrected, with letters twice as large (am)');
  await letters(page, 1);
  await page.goto(first.link);
  await button(main(page), 'Confirm my address').tap();
  await main(page).getByRole('alert').filter({ hasText: 'This link does not work' }).waitFor();
  console.log('1 a mistyped address is corrected with the password: a link goes to the new one alone, and the link in the stranger\'s inbox has ended');

  // 2. Until then nothing has changed.
  expect(await signsIn(TYPO), 'the old address does not sign in any more before the new one is confirmed');
  expect(!(await signsIn(RIGHT)), 'the new address signs in before it is confirmed');
  console.log('2 until the link is opened the old address signs in, and the new one does not');

  // 3. The link. Opened somewhere else, where nobody is signed in, the page says with what to sign in.
  const elsewhere = await (await browser.newContext(PHONE)).newPage();
  watch(elsewhere, 'elsewhere');
  await elsewhere.goto(sent[0].link);
  await main(elsewhere).getByText('If you corrected your address, sign in with the one you used until now.', { exact: false }).waitFor();
  await accessible(elsewhere, 'confirming a corrected address, signed out (en)');
  await elsewhere.context().close();
  await page.goto('about:blank'); // only what stands after the # would change
  await page.goto(sent[0].link);
  await main(page).getByText(`Press the button to confirm that ${RIGHT} is your address.`).waitFor();
  await page.waitForFunction(() => !window.location.hash);
  await accessible(page, 'confirming a corrected address (en)');
  await shot(page, 'confirm-en');
  await button(main(page), 'Confirm my address').tap();
  await main(page).getByText('Your email address is confirmed.', { exact: true }).waitFor();
  await page.goto(`${BASE}/en/account?show=security`);
  await ways(page).getByText('Confirmed', { exact: true }).waitFor();
  expect((await ways(page).innerText()).includes(RIGHT) && !(await ways(page).innerText()).includes(TYPO), 'the account page does not show the corrected address');
  expect(await ways(page).locator('[data-new-email], [data-correct-email]').count() === 0, 'a confirmed address can still be corrected here');
  await page.goto(`${BASE}/en/account?show=messages`);
  await main(page).getByText(`The email address of your ${BRAND} account was corrected.`, { exact: false }).first().waitFor();
  expect(await signsIn(RIGHT) && !(await signsIn(TYPO)), 'after the confirmation the wrong address signs in');
  console.log('3 the link names the new address; confirmed, it is the account\'s, and the old one opens nothing');

  // 4. An address somebody has: the same words, and nobody is told.
  const words = async (who, email) => {
    const other = await registered(who, `${who}.${RUN}@exmaple.com`);
    mail.deliver();
    await correct(other, email, PASSWORD);
    await readOut(other, SENT, `after ${who} corrected an address`);
    await ways(other).locator('[data-new-email]').waitFor();
    const said = (await ways(other).innerText()).replaceAll(email, 'THE ADDRESS').replaceAll(`${who}.${RUN}@exmaple.com`, 'THE OLD ONE');
    const emails = mail.deliver();
    await other.context().close();
    return { said, emails };
  };
  const taken = await words('taken', RIGHT);
  const free = await words('free', `nobody.${RUN}@example.com`);
  expect(taken.said === free.said, `the page tells whether somebody has the address:\n${taken.said}\n---\n${free.said}`);
  expect(taken.emails.length === 0 && free.emails.length === 1, `emails: ${taken.emails.length} for an address somebody has, ${free.emails.length} for a free one`);
  console.log('4 whether or not another account has the address, the page says the same; only the free one gets an email');

  // A wrong password (400) and the link that had ended (400).
  nothingElseWentWrong([['sara', 400], ['sara', 400]]);
  console.log('correcting an email address: all steps passed');
} finally {
  await browser.close();
  mail.stop();
}
