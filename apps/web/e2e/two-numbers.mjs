// Two Telegram numbers on one phone, and the names of a product's details (D-160), against a
// running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data), with
// Telegram switched on with test-only values:
//
//   MARKX_DEMO_TOTP_SECRET=SECRET MARKX_TELEGRAM_WEBHOOK_SECRET=... MARKX_TELEGRAM_BOT_USERNAME=... \
//     node e2e/two-numbers.mjs [screenshot-folder]
//
// Telegram is played by this script, which calls the API's webhook as Telegram would. Nothing
// is sent to Telegram or received from it.
//
// 1. A member of staff is signed in with their other number. The staff sign-in says with
//    which account, and one press signs out and shows Telegram, and nothing else, on the same
//    page; a number that MarkX does not know makes no account there; the right one goes on to
//    the page they had asked for.
// 2. The link for a new password, opened with the other number: the page says which account is
//    open and that the link may belong to another one; after the change it works without being
//    opened again.
// 3. Somebody who signed in with an email address gets the same way, for the link too.
// 4. Staff correct the name of a detail and of one of its choices, in both languages, on a phone.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, expect, fits, letters, main, nothingElseWentWrong, PHONE, signInStaff, totp, watch } from './phone.mjs';
import { codeOf, signInBox, typeCode } from './telegram-code.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const API = process.env.MARKX_API_ORIGIN || 'http://127.0.0.1:8000';
const { MARKX_TELEGRAM_WEBHOOK_SECRET: SECRET, MARKX_TELEGRAM_BOT_USERNAME: BOT } = process.env;
const [shots] = process.argv.slice(2);
if (!(SECRET && BOT)) throw new Error("set MARKX_TELEGRAM_WEBHOOK_SECRET and MARKX_TELEGRAM_BOT_USERNAME to the API's test-only values");
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const digits = (n) => String(randomInt(10 ** n)).padStart(n, '0');
const said = (text, who) => text.replace('{who}', who);
const run = digits(6);
const [mine, other, nobody] = [16, 17, 18].map((n) => ({ phone: `+2519${n}${run}`, telegram: 700_000_000 + n * 1_000_000 + Number(run) }));
const password = 'demo-only-two-numbers-1';
const fresh = 'demo-only-two-numbers-2';

function python(script, ...args) {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys
from datetime import UTC, datetime
from sqlalchemy import select, update
from markx.accounts import service
from markx.accounts.models import StaffMember, StaffRole, User
from markx.audit.service import Actor
from markx.core.db import session_scope
from markx.teams import staff_keys
with session_scope() as db:
${script.trim().split('\n').map((line) => `    ${line}`).join('\n')}`, ...args], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the demo data: ${done.stderr.slice(-700)}`);
  return done.stdout.trim();
}
/** Half a minute goes by: the code that was used last is an old one. */
const later = () => python('db.execute(update(StaffMember).where(StaffMember.user_id == select(User.id).where(User.phone == sys.argv[1]).scalar_subquery()).values(totp_last_step=None))', mine.phone);

let updateId = randomInt(1_000_000_000);
async function telegramSends(from, message) {
  const update = { update_id: ++updateId, message: { message_id: 1, date: Math.floor(Date.now() / 1000), from: { id: from, is_bot: false, first_name: 'Journey' }, chat: { id: from, type: 'private' }, ...message } };
  const r = await fetch(`${API}/api/v1/telegram/webhook`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': SECRET }, body: JSON.stringify(update) });
  expect(r.status === 200, `webhook answered ${r.status}`);
  return r.json();
}
/** On the page: the button, Telegram on the phone, the code. */
async function withTelegram(page, lang, { phone, telegram }) {
  await page.locator('section[data-telegram-sign-in] button').first().click();
  const open = page.locator('section[data-telegram-sign-in=waiting] a');
  await open.waitFor();
  const start = new RegExp(`^https://t\\.me/${BOT}\\?start=(si-[A-Za-z0-9_-]{43})$`).exec(await open.getAttribute('href'))?.[1];
  expect(start, 'the button does not open the bot');
  await telegramSends(telegram, { text: `/start ${start}` });
  const answer = await telegramSends(telegram, { contact: { phone_number: phone.slice(1), first_name: 'Journey', user_id: telegram } });
  await signInBox(page).waitFor({ timeout: 15_000 });
  await typeCode(signInBox(page), codeOf(answer));
}
const session = (page) => page.evaluate(async () => { const r = await fetch('/api/v1/me'); return r.ok ? (await r.json()).phone : null; });

const browser = await chromium.launch();
try {
  const secret = python(`
secret = service.create_staff(db, raw_phone=sys.argv[1], name='Demo Two Numbers', role=StaffRole.CATALOGUE, password=sys.argv[3], actor_user_id=None).totp_secret
now = datetime.now(UTC)
db.flush()
db.add(User(phone=sys.argv[4], name='Demo Other Number'))
db.flush()
for phone, telegram in ((sys.argv[1], sys.argv[2]), (sys.argv[4], sys.argv[5])):
    db.execute(update(User).where(User.phone == phone).values(telegram_id=int(telegram), bound_telegram_id=int(telegram), telegram_linked_at=now))
print(secret)`, mine.phone, String(mine.telegram), password, other.phone, String(other.telegram));
  const opened = async (who) => {
    const context = await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) });
    const page = await context.newPage();
    watch(page, who);
    return page;
  };
  /** A picture for a phone and for a computer, with numbers that nobody can have. */
  const shot = async (page, picture, lang) => {
    if (!shots) return;
    await page.addStyleTag({ content: '.bottom-bar { position: static !important; }' });
    await page.waitForTimeout(1_100);
    await page.evaluate((all) => {
      const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      while (texts.nextNode()) for (const number of all) texts.currentNode.data = texts.currentNode.data.replaceAll(number, '+251900000000');
    }, [mine.phone, other.phone]);
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await page.waitForTimeout(150);
      await page.screenshot({ path: `${shots}/two-numbers-${picture}-${device}-${lang}.png`, fullPage: true });
    }
    await page.setViewportSize(PHONE.viewport);
  };
  const checked = async (page, label) => {
    await accessible(page, label);
    await page.setViewportSize({ width: 320, height: 800 });
    await fits(page, `${label}, 320 pixels`);
    await page.setViewportSize(PHONE.viewport);
    await letters(page, 2);
    await fits(page, `${label}, letters twice as large`);
    await letters(page, 1);
  };
  const onlyTelegram = async (page, label) => {
    await page.locator('section[data-telegram-sign-in=start]').waitFor();
    expect(await session(page) === null, `${label}: still signed in`);
    expect(await main(page).locator('input').count() === 0, `${label}: something else than Telegram is offered`);
    expect(await main(page).locator('a[href*="/sign-in"]').count() === 0, `${label}: a way to another sign-in`);
    expect(await page.evaluate(() => document.activeElement?.tagName === 'BUTTON' && Boolean(document.activeElement.closest('[data-telegram-sign-in]'))), `${label}: the keyboard has lost its place`);
  };

  // 1. The staff sign-in, with the other number.
  const page = await opened('two numbers');
  const wanted = '/admin/setup';
  await page.goto(`${BASE}/en${wanted}`);
  await page.waitForURL(`${BASE}/en/admin/sign-in?next=%2Fen%2Fadmin%2Fsetup`);
  await withTelegram(page, 'en', other);
  await page.locator('[data-another-account]').waitFor();
  expect(new URL(page.url()).searchParams.get('next') === `/en${wanted}`, 'the page they asked for is forgotten');
  for (const lang of ['am', 'en']) {
    const k = words[lang].staffKeys;
    await page.goto(`${BASE}/${lang}/admin/sign-in?next=%2F${lang}%2Fadmin%2Fsetup`, { waitUntil: 'networkidle' });
    await main(page).getByText(said(k.openAccount, other.phone)).waitFor();
    await main(page).getByText(k.mustBeStaff).waitFor();
    await checked(page, `the staff sign-in with another number (${lang})`);
    await shot(page, 'sign-in', lang);
  }
  // Password and code of the staff account, with the other number: the words name it.
  await page.fill('input[name=password]', password);
  await page.fill('input[name=totp]', totp(secret));
  await page.getByRole('button', { name: 'Sign in', exact: true }).tap();
  await main(page).getByText(said(words.en.staffKeys.stepWrong, other.phone)).waitFor();
  await page.getByRole('button', { name: words.en.staffKeys.another }).tap();
  await onlyTelegram(page, 'the staff sign-in after the press');
  await checked(page, 'only Telegram');
  await shot(page, 'only-telegram', 'en');
  await page.goto(page.url().replaceAll('/en/', '/am/').replaceAll('%2Fen%2F', '%2Fam%2F'), { waitUntil: 'networkidle' });
  await onlyTelegram(page, 'the same in Amharic');
  await checked(page, 'only Telegram (am)');
  await shot(page, 'only-telegram', 'am');
  await page.goto(`${BASE}/en/admin/sign-in?next=%2Fen%2Fadmin%2Fsetup&way=telegram`, { waitUntil: 'networkidle' });
  // A number that MarkX has never seen: nobody is signed in, and no account is made.
  await withTelegram(page, 'en', nobody);
  await main(page).getByText(words.en.staffKeys.unknownTelegram).waitFor({ timeout: 15_000 });
  expect(await session(page) === null && await main(page).locator('input').count() === 0, 'an unknown Telegram account is offered something else');
  await checked(page, 'a Telegram account that MarkX does not know');
  await shot(page, 'unknown', 'en');
  await page.goto(`${BASE}/am/admin/sign-in?next=%2Fam%2Fadmin%2Fsetup&way=telegram`, { waitUntil: 'networkidle' });
  await main(page).getByText(words.am.staffKeys.unknownTelegram).waitFor({ timeout: 15_000 });
  await checked(page, 'a Telegram account that MarkX does not know (am)');
  await shot(page, 'unknown', 'am');
  await page.goto(`${BASE}/en/admin/sign-in?next=%2Fen%2Fadmin%2Fsetup&way=telegram`, { waitUntil: 'networkidle' });
  await withTelegram(page, 'en', mine);
  await main(page).getByText(said(words.en.staffKeys.openAccount, mine.phone)).waitFor({ timeout: 15_000 });
  await page.fill('input[name=password]', password);
  await page.fill('input[name=totp]', totp(secret));
  await page.getByRole('button', { name: 'Sign in', exact: true }).tap();
  await page.waitForURL(`${BASE}/en${wanted}`);
  await later();
  console.log('1 the staff sign-in says which account is open; one press, Telegram alone, and the page they had asked for');

  // 2. A link for a forgotten password, opened with the other number.
  const link = python(`
staff = db.scalars(select(StaffMember).join(User, User.id == StaffMember.user_id).where(User.phone == sys.argv[1]).with_for_update()).one()
print(staff_keys.make_link(db, Actor.system(), staff, language='am', lost='password').url)`, mine.phone).replace(/^https?:\/\/[^/]+/, BASE);
  const person = await opened('the link');
  const strange = async (lang) => {
    const k = words[lang].staffKeys;
    await main(person).getByText(said(k.linkOther, other.phone)).waitFor();
    await main(person).getByText(words[lang].apiErrors.authenticator_link_ended).waitFor();
  };
  await person.goto(link);
  // Not signed in: Telegram is on this very page, and nothing else.
  await person.locator('section[data-telegram-sign-in=start]').waitFor();
  expect(await main(person).locator('input, a[href*="/sign-in"]').count() === 0, 'the page of a link offers more than Telegram');
  await checked(person, 'a link, not signed in (am)');
  await shot(person, 'link-sign-in', 'am');
  await withTelegram(person, 'am', other);
  await strange('am');
  await checked(person, 'a link of another account (am)');
  await shot(person, 'link', 'am');
  await person.goto(`${BASE}/en/admin/new-authenticator`, { waitUntil: 'networkidle' });
  await strange('en');
  await checked(person, 'a link of another account (en)');
  await shot(person, 'link', 'en');
  await person.getByRole('button', { name: words.en.staffKeys.another }).tap();
  await onlyTelegram(person, 'the page of the link after the press');
  await shot(person, 'link-sign-in', 'en');
  await withTelegram(person, 'en', mine);
  await main(person).getByText(words.en.staffKeys.pageLeadPassword).waitFor({ timeout: 15_000 });
  expect(!(await person.evaluate(() => location.href)).includes('#'), 'the link stands in the address');
  await main(person).getByLabel(words.en.staffKeys.code).fill(totp(secret));
  await main(person).getByLabel(words.en.staffKeys.newPassword, { exact: false }).first().fill(fresh);
  await main(person).getByLabel(words.en.staffKeys.newAgain).fill(fresh);
  await main(person).getByRole('button', { name: words.en.staffKeys.savePassword }).tap();
  await main(person).getByText(words.en.staffKeys.linkDonePassword).waitFor();
  expect(await person.evaluate(() => sessionStorage.getItem('markx.new-authenticator')) === null, 'a used link is kept');
  await later();
  console.log('2 the link says that it may belong to another account, and works after the change without being opened again');

  // 3. Signed in with an email address: the same way, with one press.
  const again = python(`
staff = db.scalars(select(StaffMember).join(User, User.id == StaffMember.user_id).where(User.phone == sys.argv[1]).with_for_update()).one()
print(staff_keys.make_link(db, Actor.system(), staff, language='en', lost='password').url)`, mine.phone).replace(/^https?:\/\/[^/]+/, BASE);
  const mail = await opened('the email account');
  await mail.goto(`${BASE}/en/register`, { waitUntil: 'networkidle' });
  const address = `two.numbers.${run}@example.com`;
  await mail.locator('input[name=name]').fill('Demo Email');
  await mail.locator('input[name=email]').fill(address);
  await mail.locator('input[name=password]').first().fill('demo-only-email-password');
  await mail.getByRole('button', { name: words.en.email.create }).tap();
  await mail.waitForURL((url) => !url.pathname.endsWith('/register'));
  await mail.goto(`${BASE}/en/admin/sign-in`, { waitUntil: 'networkidle' });
  await main(mail).getByText(said(words.en.staffKeys.openAccount, address)).waitFor();
  expect(await main(mail).locator('input').count() === 0, 'somebody with an email address is asked for the staff password');
  await mail.goto(again);
  await main(mail).getByText(said(words.en.staffKeys.linkOther, address)).waitFor();
  await mail.getByRole('button', { name: words.en.staffKeys.another }).tap();
  await onlyTelegram(mail, 'after the email address');
  await withTelegram(mail, 'en', mine);
  await main(mail).getByText(words.en.staffKeys.pageLeadPassword).waitFor({ timeout: 15_000 });
  console.log('3 an email address opens neither; one press leads to Telegram');

  // 4. The names of a detail and of a choice, on a phone.
  const desk = await opened('the catalogue');
  const refusals = await signInStaff(desk, process.env.MARKX_DEMO_TOTP_SECRET);
  const detail = () => main(desk).locator('[data-names=colour]');
  const name = (part, field) => part.locator(`input[name=${field}]`).first();
  const choice = () => detail().locator('[data-choice=black]');
  const before = {};
  const correct = async (part, values, lang) => {
    for (const [field, value] of Object.entries(values)) await name(part, field).fill(value);
    await part.getByRole('button', { name: words[lang].admin.namesSave }).first().tap();
    await part.getByText(words[lang].admin.done).first().waitFor();
  };
  for (const lang of ['am', 'en']) {
    await desk.goto(`${BASE}/${lang}/admin/setup`, { waitUntil: 'networkidle' });
    await detail().locator('summary').first().tap();
    await choice().locator('summary').tap();
    before[lang] ??= { detail: await name(detail(), lang).inputValue(), choice: await name(choice(), lang).inputValue() };
    await checked(desk, `the names of a detail (${lang})`);
    if (shots) {
      for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
        await desk.setViewportSize(size);
        await detail().evaluate((part) => part.scrollIntoView({ block: 'start' }));
        await desk.waitForTimeout(1_100);
        await desk.screenshot({ path: `${shots}/names-of-details-${device}-${lang}.png` });
      }
      await desk.setViewportSize(PHONE.viewport);
    }
  }
  await correct(detail(), { am: `${before.am.detail} ማሳያ`, en: `${before.en.detail} demo` }, 'en');
  await correct(choice(), { am: `${before.am.choice} ማሳያ` }, 'en');
  await desk.goto(`${BASE}/am/admin/setup`, { waitUntil: 'networkidle' });
  await main(desk).getByText(`${before.am.detail} ማሳያ`).first().waitFor();
  await detail().locator('summary').first().tap();
  await detail().getByText(`${before.am.choice} ማሳያ`).first().waitFor();
  // What buyers read says it too.
  const buyer = await opened('a buyer');
  await buyer.goto(`${BASE}/am/p/tecno-spark-20`, { waitUntil: 'networkidle' });
  expect((await main(buyer).innerText()).includes(`${before.am.choice} ማሳያ`), 'the product still has the old name');
  // And back, for the journeys after this one.
  await choice().locator('summary').tap();
  await correct(choice(), { am: before.am.choice }, 'am');
  await correct(detail(), { am: before.am.detail, en: before.en.detail }, 'am');
  console.log('4 staff correct the name of a detail and of a choice, and buyers read it at once');

  python('db.execute(update(StaffMember).where(StaffMember.user_id == select(User.id).where(User.phone == sys.argv[1]).scalar_subquery()).values(is_active=False))', mine.phone);
  nothingElseWentWrong([
    ...['two numbers', 'two numbers', 'two numbers', 'two numbers'].map((who) => [who, 401]),
    ...Array(4).fill(['the link', 401]), ...Array(4).fill(['the link', 409]), ...Array(4).fill(['the email account', 401]), ...Array(2).fill(['the email account', 409]),
    ...Array(refusals).fill(['the catalogue', 401]),
  ]);
} finally {
  await browser.close();
}
