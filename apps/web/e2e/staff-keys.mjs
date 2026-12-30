// Staff change their own password and authenticator (D-151), against a running API (8000) and
// web app (3000) filled by scripts/seed_demo.py (DEMO data), on a phone of 360 pixels:
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/staff-keys.mjs [screenshot-folder]
//
// 1. A new member of the support team finds "My sign-in" under "More". Two new passwords that
//    differ, and a wrong code, change nothing; then the password is changed, and the same
//    person is signed out elsewhere.
// 2. A new authenticator: the key once, as text to copy, behind a button that opens the app,
//    and as a picture; a wrong code; then the new one counts and the old one does not.
// 3. The phone is lost: the super administrator reads whose link it is and confirms; the
//    person opens it, signs in, gives the staff password and sets up another one, once.
// 4. The staff password is forgotten (D-158): the sign-in says who can help; a link for the
//    password asks for a code from the authenticator and a new password twice.
// 5. Both are lost: the super administrator first says that they have spoken with the person,
//    who then sets up both; nothing counts before the last step.
// The pictures show a made-up key and a made-up link, never the ones that work here.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, connection, expect, fits, letters, main, nothingElseWentWrong, PHONE, proveStaff, signIn, signInStaff, totp, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const [shots] = process.argv.slice(2);
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const k = words.en.staffKeys;
const phone = `0916${String(randomInt(1e6)).padStart(6, '0')}`;
const name = `Demo Keys ${randomInt(1e4)}`;
const [first, second] = ['demo-only-first-password', 'demo-only-second-password'];
const said = (text, values) => Object.entries(values).reduce((all, [name, value]) => all.replace(`{${name}}`, value), text);
const MADE_UP = 'EXAMPLEKEYNOTREALEXAMPLEKEYNOTRE';

function python(script, ...args) {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys
from sqlalchemy import select, update
from markx.accounts import service
from markx.accounts.models import StaffMember, StaffRole, User
from markx.core.db import session_scope
with session_scope() as db:
${script.trim().split('\n').map((line) => `    ${line}`).join('\n')}`, ...args], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the demo data: ${done.stderr.slice(-700)}`);
  return done.stdout.trim();
}
/** Half a minute goes by: the code that was used last is an old one. */
const later = () => python('db.execute(update(StaffMember).where(StaffMember.user_id == select(User.id).where(User.phone == sys.argv[1]).scalar_subquery()).values(totp_last_step=None))', `+251${phone.slice(1)}`);

const browser = await chromium.launch();
try {
  let secret = python('print(service.create_staff(db, raw_phone=sys.argv[1], name=sys.argv[2], role=StaffRole.SUPPORT, password=sys.argv[3], actor_user_id=None).totp_secret)', phone, name, first);
  const opened = async (who) => {
    const context = await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}), permissions: ['clipboard-read', 'clipboard-write'] });
    const page = await context.newPage();
    watch(page, who);
    return page;
  };
  /** The staff sign-in; true when it let them in. */
  const enter = async (page, password, key) => {
    await page.goto(`${BASE}/en/admin/sign-in`);
    await page.fill('input[name=phone]', phone);
    await page.fill('input[name=password]', password);
    await page.fill('input[name=totp]', totp(key));
    await page.getByRole('button', { name: 'Sign in', exact: true }).tap();
    return Promise.race([
      page.waitForURL(/\/en\/admin(?!\/sign-in)/).then(() => true),
      page.locator('form [role=alert]').waitFor().then(() => false),
    ]);
  };
  const shot = async (page, picture, lang) => {
    if (!shots) return;
    // The whole page on one picture, without the bar at the bottom across its middle, and
    // once the buttons take a tap again.
    await page.addStyleTag({ content: '.bottom-bar { position: static !important; }' });
    await page.waitForTimeout(1_100);
    // Nor a number that somebody could have.
    await page.evaluate((number) => {
      const all = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      while (all.nextNode()) all.currentNode.data = all.currentNode.data.replaceAll(number, '+251900000000');
    }, `+251${phone.slice(1)}`);
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await page.waitForTimeout(150);
      await page.screenshot({ path: `${shots}/staff-keys-${picture}-${device}-${lang}.png`, fullPage: true });
    }
  };
  /** Checked at the widths of phones and of a computer, and with letters twice as large. */
  const checked = async (page, label) => {
    await accessible(page, label);
    await page.setViewportSize({ width: 320, height: 800 });
    await fits(page, `${label}, 320 pixels`);
    await page.setViewportSize(PHONE.viewport);
    await letters(page, 2);
    await fits(page, `${label}, letters twice as large`);
    // The phone's own, wider letters stand there until MarkX's have arrived.
    const own = await page.addStyleTag({ content: '* { font-family: "DejaVu Sans", Verdana, sans-serif !important }' });
    await fits(page, `${label}, the phone's own letters, twice as large`);
    await own.evaluate((style) => style.remove());
    await letters(page, 1);
  };

  // 1. The password.
  const mine = await opened('the member of staff');
  expect(await enter(mine, first, secret), 'the new member of staff cannot sign in');
  await later();
  const elsewhere = await opened('the same elsewhere');
  expect(await enter(elsewhere, first, secret), 'nor on another phone');
  await later();
  for (const lang of ['am', 'en']) {
    await mine.goto(`${BASE}/${lang}/admin/more`, { waitUntil: 'networkidle' });
    await main(mine).getByRole('link', { name: words[lang].staffKeys.title }).tap();
    await mine.waitForURL(`${BASE}/${lang}/admin/my-sign-in`);
    await mine.getByRole('heading', { name: words[lang].staffKeys.title, level: 1 }).waitFor();
    await mine.waitForLoadState('networkidle');
    await checked(mine, `"My sign-in" (${lang})`);
    await shot(mine, 'page', lang);
    await mine.setViewportSize(PHONE.viewport);
  }
  const passwords = main(mine).locator('section[aria-labelledby=my-password]');
  const typed = async (again, code) => {
    await passwords.getByLabel(k.newPassword, { exact: false }).first().fill(second);
    await passwords.getByLabel(k.newAgain).fill(again);
    await passwords.getByLabel(k.current).fill(first);
    await passwords.getByLabel(k.code).fill(code);
    await passwords.getByRole('button', { name: k.savePassword }).tap();
  };
  await typed(`${second}x`, totp(secret));
  await passwords.getByText(k.newDiffers).waitFor();
  await mine.waitForTimeout(1_100);
  await typed(second, '000000');
  await passwords.getByText(k.wrong).waitFor();
  await mine.waitForTimeout(1_100);
  await typed(second, totp(secret));
  await passwords.getByText(k.passwordDone).waitFor();
  await elsewhere.goto(`${BASE}/en/admin/my-sign-in`);
  await elsewhere.waitForURL(`${BASE}/en/admin/sign-in?next=%2Fen%2Fadmin%2Fmy-sign-in`);
  console.log('1 the password is changed on the phone with the old one and a code; two that differ and a wrong code change nothing; the other phone is signed out');

  // 2. The authenticator.
  const box = (page) => main(page).locator('section[aria-labelledby=my-authenticator]');
  const begin = async (page, lang = 'en') => {
    const w = words[lang].staffKeys;
    await box(page).getByLabel(w.current).fill(second);
    await box(page).getByLabel(w.code).fill(totp(secret));
    await box(page).getByRole('button', { name: w.begin }).tap();
    await box(page).locator('[data-new-key]').waitFor();
  };
  // What a picture shows is made up: this answer comes from here, and MarkX is not asked.
  const pretend = (page, path) => page.route(`**${path}`, (route) => route.fulfill({
    status: 201, contentType: 'application/json',
    body: JSON.stringify({ totp_secret: MADE_UP, provisioning_uri: `otpauth://totp/MarkX:%2B251900000000%202026-12-27?secret=${MADE_UP}&issuer=MarkX`, expires_at: new Date(Date.now() + 9e5).toISOString() }),
  }));
  const BEGIN = '/api/v1/admin/my-sign-in/authenticator';
  await pretend(mine, BEGIN);
  for (const lang of ['am', 'en']) {
    await mine.goto(`${BASE}/${lang}/admin/my-sign-in`, { waitUntil: 'networkidle' });
    await begin(mine, lang);
    await checked(mine, `the new key (${lang})`);
    await shot(mine, 'key', lang);
    await mine.setViewportSize(PHONE.viewport);
  }
  await mine.unroute(`**${BEGIN}`);
  await later();
  await mine.goto(`${BASE}/en/admin/my-sign-in`, { waitUntil: 'networkidle' });
  await begin(mine);
  // Read out when it comes, and then the keyboard stays where the person is: also while the
  // page wakes up, and after a wrong code.
  const at = () => mine.evaluate(() => document.activeElement?.id || document.activeElement?.getAttribute('name'));
  expect(await at() === 'new-key', `after the key came the keyboard stands on ${await at()}`);
  await box(mine).getByLabel(k.newCode).focus();
  await mine.waitForTimeout(1_500);
  expect(await at() === 'new_code', `the keyboard was taken from the code to ${await at()}`);
  const made = await box(mine).locator('code').innerText();
  expect(/^[A-Z2-7]{32}$/.test(made), 'the key as text is not a key');
  const address = await box(mine).getByRole('link', { name: k.open }).getAttribute('href');
  expect(address.startsWith('otpauth://totp/MarkX') && new URL(address).searchParams.get('secret') === made, 'the button does not open the app with this key');
  expect((await box(mine).getByRole('img', { name: k.qrAlt }).getAttribute('src')).startsWith('data:image/svg+xml,'), 'there is no picture to scan');
  await box(mine).getByRole('button', { name: k.copy }).tap();
  await box(mine).getByText(k.copied).waitFor();
  expect(await mine.evaluate(() => navigator.clipboard.readText()) === made, 'the copied key is another one');
  expect(!(await mine.evaluate(() => JSON.stringify([location.href, { ...localStorage }, { ...sessionStorage }]))).includes(made), 'the key is kept on the phone');
  const confirm = async (code) => {
    await box(mine).getByLabel(k.newCode).fill(code);
    await box(mine).getByRole('button', { name: k.finish }).tap();
  };
  await confirm('000000');
  await box(mine).getByText(words.en.apiErrors.staff_code_invalid).waitFor();
  await mine.waitForTimeout(1_100);
  await confirm(totp(made));
  await box(mine).getByText(k.authDone).waitFor();
  expect(await box(mine).locator('[data-new-key]').count() === 0, 'the key still stands there');
  await mine.reload();
  expect(!(await mine.content()).includes(made), 'the key is shown a second time');
  await later();
  expect(!(await enter(elsewhere, second, secret)), 'the old authenticator still signs in');
  expect(await enter(elsewhere, second, made), 'the new authenticator does not sign in');
  secret = made;
  await later();
  console.log('2 a new authenticator: the key once, to copy, to open and to scan; it counts after its first code, and the old one no longer');

  // 3. The phone is lost.
  const boss = await opened('the super administrator');
  const refusals = await signInStaff(boss, process.env.MARKX_DEMO_TOTP_SECRET);
  const LINK = '/authenticator-link?lang=';
  /** What stands beside the member of staff, in the middle of the screen. */
  const shotOf = async (page, picture, lang) => {
    if (!shots) return;
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await row().locator('[data-lost]').evaluate((part) => part.scrollIntoView({ block: 'center' }));
      await page.waitForTimeout(150);
      await page.screenshot({ path: `${shots}/staff-keys-${picture}-${device}-${lang}.png` });
    }
    await page.setViewportSize(PHONE.viewport);
  };
  const row = () => main(boss).locator('li').filter({ hasText: name });
  await boss.route(`**${LINK}*`, (route) => route.fulfill({
    status: 201, contentType: 'application/json',
    body: JSON.stringify({ link: `${BASE}/en/admin/new-authenticator#${'0123456789abcdef'.repeat(4)}`, expires_at: new Date(Date.now() + 864e5).toISOString() }),
  }));
  const choose = async (lang, lost = 'Authenticator') => {
    const w = words[lang].staffKeys;
    await row().getByRole('button', { name: w.lost }).tap();
    await row().getByRole('radio').first().waitFor();
    expect(await row().getByRole('radio', { checked: true }).count() === 0 && await row().getByRole('button', { name: w.goOn }).isDisabled(), 'something is chosen before anybody has said what was lost');
    await row().getByLabel(w[`lost${lost}`], { exact: true }).check();
  };
  const ask = async (lang, lost) => {
    const w = words[lang].staffKeys;
    await boss.goto(`${BASE}/${lang}/admin/staff`, { waitUntil: 'networkidle' });
    await choose(lang, lost);
    if (lost === 'Both') {
      expect(await row().getByRole('button', { name: w.goOn }).isDisabled(), 'a link for both without having spoken with the person');
      await row().getByRole('checkbox').check();
      await checked(boss, `what was lost (${lang})`);
      await shotOf(boss, 'what-was-lost', lang);
    }
    await row().getByRole('button', { name: w.goOn }).tap();
    await row().getByText(name, { exact: false }).nth(1).waitFor();
    expect((await row().innerText()).includes(said(w.wasLost, { what: w[`lost${lost ?? 'Authenticator'}`] })), 'the question does not say what was lost');
    expect((await row().innerText()).includes(phone.slice(-4)), 'the question does not say whose number it is');
  };
  for (const lang of ['am', 'en']) {
    await ask(lang);
    await checked(boss, `whose link it is (${lang})`);
    await row().getByRole('button', { name: words[lang].staffKeys.lostYes }).tap();
    await row().locator('[data-authenticator-link]').first().waitFor();
    await checked(boss, `the link (${lang})`);
    await row().scrollIntoViewIfNeeded();
    await shotOf(boss, 'link', lang);
  }
  await boss.unroute(`**${LINK}*`);
  await ask('en');
  await row().getByRole('button', { name: k.lostNo }).tap();
  expect(await row().locator('[data-authenticator-link]').count() === 0, 'a link was made although the answer was no');
  await boss.waitForTimeout(1_100);
  await choose('en');
  await row().getByRole('button', { name: k.goOn }).tap();
  await boss.waitForTimeout(1_100);
  await row().getByRole('button', { name: k.lostYes }).tap();
  const link = await row().locator('[data-authenticator-link]').first().innerText();
  const person = await opened('who lost it');
  await person.goto(link);
  await main(person).getByText(k.signInFirst).waitFor();
  expect(!person.url().includes('#'), 'the link still stands in the address');
  await main(person).getByRole('link').tap();
  await person.waitForURL(/\/en\/sign-in\?next=/);
  await signIn(person, phone);
  await person.waitForURL(`${BASE}/en/admin/new-authenticator`);
  const begins = async (lang) => {
    const w = words[lang].staffKeys;
    await main(person).getByLabel(w.current).fill(second);
    await main(person).getByRole('button', { name: w.begin }).tap();
    await main(person).locator('[data-new-key]').waitFor();
  };
  const WITH_LINK = '/api/v1/me/staff-authenticator/begin';
  await pretend(person, WITH_LINK);
  for (const lang of ['am', 'en']) {
    await person.goto(`${BASE}/${lang}/admin/new-authenticator`, { waitUntil: 'networkidle' });
    await main(person).getByText(words[lang].staffKeys.pageLead).waitFor();
    await checked(person, `the page of the link (${lang})`);
    await shot(person, 'lost', lang);
    await person.setViewportSize(PHONE.viewport);
    await begins(lang);
    await checked(person, `the new key by a link (${lang})`);
  }
  await person.unroute(`**${WITH_LINK}`);
  await person.reload();
  await begins('en');
  const another = await main(person).locator('code').innerText();
  await main(person).getByLabel(k.newCode).fill(totp(another));
  await main(person).getByRole('button', { name: k.finish }).tap();
  await main(person).getByText(k.linkDone).waitFor();
  await person.goto(`${BASE}/en`);
  await person.goto(link);
  await main(person).getByText(words.en.apiErrors.authenticator_link_ended).waitFor();
  await later();
  expect(!(await enter(elsewhere, second, secret)), 'the lost authenticator still signs in');
  expect(await enter(elsewhere, second, another), 'the authenticator set up with the link does not sign in');
  console.log('3 a lost authenticator: the super administrator reads whose link it is and says yes; it leads through the own sign-in and the staff password to a new one, once');

  // 4. The password is forgotten.
  const [third, fourth] = ['demo-only-third-password', 'demo-only-fourth-password'];
  for (const lang of ['am', 'en']) {
    await elsewhere.context().clearCookies();
    await elsewhere.goto(`${BASE}/${lang}/admin/sign-in`, { waitUntil: 'networkidle' });
    await main(elsewhere).getByText(words[lang].staffKeys.signInHelp).waitFor();
    await checked(elsewhere, `the staff sign-in, and who can help (${lang})`);
    await shot(elsewhere, 'sign-in-help', lang);
    await elsewhere.setViewportSize(PHONE.viewport);
  }
  const linkFor = async (lost) => {
    for (const lang of lost === 'Both' ? ['am', 'en'] : ['en']) await ask(lang, lost);
    await boss.waitForTimeout(1_100);
    await proveStaff(caller(boss));
    await row().getByRole('button', { name: k.lostYes }).tap();
    return row().locator('[data-authenticator-link]').first().innerText();
  };
  await person.goto(await linkFor('Password'));
  for (const lang of ['am', 'en']) {
    await person.goto(`${BASE}/${lang}/admin/new-authenticator`, { waitUntil: 'networkidle' });
    await main(person).getByText(words[lang].staffKeys.pageLeadPassword).waitFor();
    await checked(person, `the link for a forgotten password (${lang})`);
    await shot(person, 'forgotten', lang);
    await person.setViewportSize(PHONE.viewport);
  }
  expect(await person.getByLabel(k.current).count() === 0, 'somebody who forgot the password is asked for it');
  const renew = async (again, code) => {
    await main(person).getByLabel(k.code).fill(code);
    await main(person).getByLabel(k.newPassword, { exact: false }).first().fill(third);
    await main(person).getByLabel(k.newAgain).fill(again);
    await main(person).getByRole('button', { name: k.savePassword }).tap();
  };
  await renew(`${third}x`, totp(another));
  await main(person).getByText(k.newDiffers).waitFor();
  await person.waitForTimeout(1_100);
  await renew(third, '000000');
  await main(person).getByText(k.wrongCode).waitFor();
  await person.waitForTimeout(1_100);
  await later();
  // The answer is lost on the way, and by the next try the code is another one.
  await person.route('**/api/v1/me/staff-authenticator/password', async (route) => {
    connection.drop();
    await route.fetch();
    await route.abort('connectionfailed');
  }, { times: 1 });
  await renew(third, totp(another));
  await main(person).getByRole('alert').waitFor();
  connection.back();
  await person.waitForTimeout(1_100);
  await renew(third, totp(another, 1));
  await main(person).getByText(k.perhapsDone).waitFor();
  await checked(person, 'the change may be made already (en)');
  await later();
  expect(!(await enter(elsewhere, second, another)), 'the forgotten password still signs in');
  expect(await enter(elsewhere, third, another), 'the new password does not sign in');
  await later();
  console.log('4 a forgotten password: the sign-in says who can help; the link asks for a code and a new password twice, also when an answer is lost, and the old one no longer counts');

  // 5. Both are lost.
  await person.goto(await linkFor('Both'));
  await main(person).getByText(k.pageLeadBoth).waitFor();
  await pretend(person, WITH_LINK);
  for (const lang of ['am', 'en']) {
    const w = words[lang].staffKeys;
    await person.goto(`${BASE}/${lang}/admin/new-authenticator`, { waitUntil: 'networkidle' });
    await main(person).getByText(w.pageLeadBoth).waitFor();
    await main(person).getByRole('button', { name: w.begin }).tap();
    await main(person).locator('[data-new-key]').waitFor();
    await checked(person, `both by a link (${lang})`);
    await shot(person, 'both', lang);
    await person.setViewportSize(PHONE.viewport);
  }
  await person.unroute(`**${WITH_LINK}`);
  await person.reload();
  await main(person).getByRole('button', { name: k.begin }).tap();
  const last = await main(person).locator('code').innerText();
  const both = async (again, code) => {
    await main(person).getByLabel(k.newPassword, { exact: false }).first().fill(fourth);
    await main(person).getByLabel(k.newAgain).fill(again);
    await main(person).getByLabel(k.newCode).fill(code);
    await main(person).getByRole('button', { name: k.finishBoth }).tap();
  };
  await both(`${fourth}x`, totp(last));
  await main(person).getByText(k.newDiffers).waitFor();
  await person.waitForTimeout(1_100);
  await both(fourth, '000000');
  await main(person).getByText(words.en.apiErrors.staff_code_invalid).waitFor();
  await person.waitForTimeout(1_100);
  await both(fourth, totp(last));
  await main(person).getByText(k.linkDoneBoth).waitFor();
  await later();
  expect(!(await enter(elsewhere, third, another)), 'the lost password and authenticator still sign in');
  expect(await enter(elsewhere, fourth, last), 'the new password and authenticator do not sign in');
  console.log('5 both lost: only after the super administrator has said that they spoke with the person; both count together, after the last step');

  nothingElseWentWrong([
    ['who lost it', 401], ['who lost it', 409], ['who lost it', 422], ['the same elsewhere', 401], ['the same elsewhere', 401],
    ['the member of staff', 401], ['the member of staff', 422], ['the same elsewhere', 401], ['the same elsewhere', 401],
    ['who lost it', 409], ...Array.from({ length: refusals }, () => ['the super administrator', 401]),
  ]);
  console.log('STAFF CHANGE THEIR OWN KEYS: ALL PASSED');
} finally {
  await browser.close();
}
