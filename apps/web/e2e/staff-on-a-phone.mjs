// The staff area on a phone (D-148), against a running API (8000) and web app (3000) filled
// by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/staff-on-a-phone.mjs [screenshot-folder]
//
// 1. "Today" says what waits, list by list, as the API counts it, and each list is one tap
//    away; below it the first goal. In both languages.
// 2. The bar at the bottom has five places; the one that is open is marked; "More" has every
//    page of the staff area in its groups.
// 3. Each of these pages fits a screen of 320 pixels, also with names longer than a line, and
//    nothing on it has to be pushed sideways; on 360 pixels also with letters twice as large.
// 4. On a wide screen the groups stand beside the page, and there is no bar; the open page
//    and "Sign out" are in sight there, also on a low laptop.
// 5. Another role sees its own lists and pages only, and no goal; when nothing waits, the
//    page says so. The role is given back at the end.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, same, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const [shots] = process.argv.slice(2);
const LANGS = ['en', 'am'];
const words = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const digits = (count) => Array.from({ length: count }, () => randomInt(10)).join('');
const say = (text, values) => Object.entries(values).reduce((all, [key, value]) => all.replaceAll(`{${key}}`, String(value)), text);
const shot = (page, name) => (shots ? page.screenshot({ path: `${shots}/staff-phone-${name}.png`, fullPage: true }) : null);
const LONG = `Yeshimebet Woldegebriel and Daughters Electronics-and-Household-Appliances ${digits(4)}`;

function python(script, ...args) {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys, uuid
from datetime import UTC, datetime, timedelta
from sqlalchemy import delete, select, update
from markx.accounts.models import StaffMember, User
from markx.catalog.models import RestrictedTerm
from markx.core.db import session_scope
from markx.ops.models import OpsAlert
from markx.payments import models as payments
from markx.sellers.models import Seller
now = datetime.now(UTC)
with session_scope() as db:
${script.trim().split('\n').map((line) => `    ${line}`).join('\n')}`, ...args], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the demo data: ${done.stderr.slice(-700)}`);
}
const role = (name) => python('db.execute(update(StaffMember).where(StaffMember.user_id == select(User.id).where(User.phone == "+251911000900").scalar_subquery()).values(role=sys.argv[1]))', name);

const browser = await chromium.launch();
try {
  // What waits: an application with a long name since three days, a wish, and an alert.
  const applicant = await (await browser.newContext(PHONE)).newPage();
  watch(applicant, 'somebody who applies');
  const phone = `0915${digits(6)}`;
  await applicant.goto(`${BASE}/en/sign-in`);
  const asks = caller(applicant);
  await asks('POST', '/api/v1/auth/otp/request', { phone, language: 'en' });
  const code = (await asks('GET', `/api/v1/dev/sms-inbox?phone=${phone}`)).body.at(-1).text.match(/\b\d{6}\b/)[0];
  expect((await asks('POST', '/api/v1/auth/otp/verify', { phone, code })).status === 200, 'signing in');
  const applied = await asks('POST', '/api/v1/seller/applications', { kind: 'business', legal_name: `${LONG} PLC (DEMO)`, trade_name: LONG, tin: `9${digits(9)}`, licence_number: 'AA/14/2/000123/2018', contact_phone: phone, shop_address: 'Merkato, Anwar Mosque street, shop 4 (demo)' });
  expect(applied.status === 201, `an application: ${applied.status} ${JSON.stringify(applied.body)}`);
  expect((await asks('POST', '/api/v1/product-requests', { query: `Extraordinarily-long-loom-with-a-name-${digits(4)}`, note: null })).status === 201, 'a wish');
  python(`shop = db.get(Seller, uuid.UUID(sys.argv[1]))
shop.review_state, shop.submitted_at = "pending", now - timedelta(days=3)
db.add(RestrictedTerm(term=sys.argv[2], normalized=sys.argv[2].lower(), reason="demo"))
db.add(OpsAlert(key="demo:staff-on-a-phone", source="watch", severity="warning", summary="A demo alert (DEMO)"))`, applied.body.id, `Forbidden-word-without-any-space-${'x'.repeat(40)}`);

  const context = await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) });
  const staff = await context.newPage();
  watch(staff, 'staff');
  // A button of a message leads to its list, also when they have to sign in first (D-150).
  const refused = await signInStaff(staff, process.env.MARKX_DEMO_TOTP_SECRET, '/en/admin/asked-for?status=to_call');
  await staff.waitForURL(`${BASE}/en/admin/asked-for?status=to_call`);
  await staff.getByRole('heading', { name: words.en.admin.askedTitle, level: 1 }).waitFor();
  const call = caller(staff);
  const today = async () => (await call('GET', '/api/v1/admin/today')).body;

  // 1. "Today".
  for (const lang of LANGS) {
    const w = words[lang].today;
    await staff.goto(`${BASE}/${lang}/admin`, { waitUntil: 'networkidle' });
    await staff.getByRole('heading', { name: words[lang].staffMenu.today, level: 1 }).waitFor();
    const { waiting, goal } = await today();
    expect(waiting.length >= 3 && waiting.some((list) => list.key === 'applications'), `what waits: ${JSON.stringify(waiting)}`);
    const rows = await main(staff).locator('section[aria-labelledby=waits] li').evaluateAll((all) => all.map((row) => [new URL(row.querySelector('a').href).pathname + new URL(row.querySelector('a').href).search, row.textContent.replace(/\s+/g, ' ')]));
    expect(same(rows.map(([href]) => href), waiting.map((list) => `/${lang}/admin/${list.path}`)), `the lists stand as ${JSON.stringify(rows.map(([href]) => href))}`);
    for (const [index, list] of waiting.entries()) {
      const [, text] = rows[index];
      expect(text.includes(w[`list_${list.key}`]) && text.includes(say(w.count, { count: list.count })), `"${text}" is not ${JSON.stringify(list)}`);
      expect(!list.since || text.includes(w.since.split('{')[0].trim()), `"${text}" does not say since when`);
    }
    const marks = await main(staff).locator('section[aria-labelledby=goal] dd').allInnerTexts();
    expect(same(marks, ['shops', 'products', 'orders'].map((key) => say(w.goalOf, goal[key]))) && same([goal.shops.of, goal.products.of, goal.orders.of], [30, 500, 50]), `the first goal: ${JSON.stringify(marks)}`);
    await accessible(staff, `"Today" (${lang})`);
    await shot(staff, `today-${lang}`);
  }
  await staff.goto(`${BASE}/en/admin`, { waitUntil: 'networkidle' });
  await main(staff).getByRole('link', { name: words.en.today.list_applications }).tap();
  await staff.waitForURL(`${BASE}/en/admin/sellers`);
  await main(staff).getByRole('link', { name: LONG }).tap();
  await staff.waitForURL(`${BASE}/en/admin/sellers/${applied.body.id}`);
  await staff.getByRole('heading', { name: LONG, level: 1 }).waitFor();
  console.log(`1 "Today" has ${(await today()).waiting.length} lists, the most urgent first, each with its number and since when; the application is two taps away; the first goal in three numbers`);

  // 2. The bar and "More".
  const m = words.en.staffMenu;
  const bar = staff.getByRole('navigation', { name: words.en.admin.title }).filter({ visible: true });
  expect(same(await bar.getByRole('link').allInnerTexts(), [m.today, m.bar_orders, m.bar_shops, m.bar_products, m.more]), 'the bar at the bottom');
  expect(await bar.locator('[aria-current]').innerText() === m.bar_shops, 'an application does not belong to "Shops"');
  for (const [name, path] of [[m.bar_orders, 'orders'], [m.bar_products, 'products'], [m.today, ''], [m.more, 'more']]) {
    await bar.getByRole('link', { name, exact: true }).tap();
    await staff.waitForURL(`${BASE}/en/admin${path ? `/${path}` : ''}`);
    await staff.waitForFunction((wanted) => document.querySelector('nav.bottom-bar [aria-current=page]')?.textContent === wanted, name);
  }
  const groups = await main(staff).locator('section').evaluateAll((all) => all.map((one) => [one.querySelector('h2').textContent, [...one.querySelectorAll('a')].map((link) => new URL(link.href).pathname.replace('/en/admin/', ''))]));
  expect(same(groups.map(([title]) => title), ['orders', 'shops', 'products', 'money', 'people', 'site'].map((key) => m[`group_${key}`])), `the groups: ${groups.map(([title]) => title)}`);
  const pages = groups.flatMap(([, paths]) => paths);
  expect(pages.length === 30 && new Set(pages).size === 30, `${pages.length} pages under "More"`);
  await main(staff).getByRole('button', { name: words.en.admin.signOut }).waitFor();
  await main(staff).getByRole('link', { name: words.en.staffKeys.title }).waitFor();
  for (const lang of LANGS) {
    await staff.goto(`${BASE}/${lang}/admin/more`, { waitUntil: 'networkidle' });
    await accessible(staff, `"More" (${lang})`);
    await shot(staff, `more-${lang}`);
  }
  console.log('2 the bar: Today, Orders, Shops, Products, More, the open one marked; "More" has 30 pages in six groups');

  // 3. On the smallest phone.
  const state = await context.storageState();
  const problems = (await call('GET', '/api/v1/admin/orders/problems')).body;
  const all = ['', 'more', 'my-sign-in', ...pages, `sellers/${applied.body.id}`, 'products/new', 'listings?product=xiaomi-redmi-13c', 'pictures?product=xiaomi-redmi-13c', 'asked-for?status=to_call', 'bills?status=draft', ...(problems[0] ? [`orders?code=${problems[0].order_code}`] : [])];
  await Promise.all([0, 1, 2].map(async (from) => {
    const small = await (await browser.newContext({ ...PHONE, viewport: { width: 320, height: 640 }, storageState: state })).newPage();
    watch(small, 'staff on a small phone');
    for (const path of all.filter((_, index) => index % 3 === from)) {
      for (const lang of LANGS) {
        await small.goto(`${BASE}/${lang}/admin${path ? `/${path}` : ''}`, { waitUntil: 'networkidle' });
        await fits(small, `/admin/${path} (${lang}) at 320 pixels`);
        const sideways = await small.evaluate(() => [...document.querySelectorAll('body *')].filter((el) => el.scrollWidth > el.clientWidth + 1 && /auto|scroll/.test(getComputedStyle(el).overflowX)).map((el) => `${el.tagName}.${String(el.className).slice(0, 60)}`));
        expect(sideways.length === 0, `/admin/${path} (${lang}) has something to push sideways: ${sideways}`);
      }
    }
    await small.setViewportSize(PHONE.viewport);
    await letters(small, 2);
    for (const path of all.filter((_, index) => index % 3 === from)) {
      await small.goto(`${BASE}/en/admin${path ? `/${path}` : ''}`, { waitUntil: 'networkidle' });
      await fits(small, `/admin/${path} with letters twice as large`);
      // The phone's own, wider letters stand there until MarkX's have arrived.
      await small.addStyleTag({ content: '* { font-family: "DejaVu Sans", Verdana, sans-serif !important }' });
      await fits(small, `/admin/${path} with the phone's own letters, twice as large`);
    }
    await small.context().close();
  }));
  console.log(`3 ${all.length} pages fit 320 pixels in both languages, and nothing on them has to be pushed sideways; 360 pixels also with letters twice as large`);

  // 4. On a wide screen.
  const wide = await (await browser.newContext({ viewport: { width: 1280, height: 900 }, storageState: state })).newPage();
  watch(wide, 'staff on a wide screen');
  await wide.goto(`${BASE}/en/admin/bills`, { waitUntil: 'networkidle' });
  const side = wide.getByRole('navigation', { name: words.en.admin.title }).filter({ visible: true });
  expect(await side.count() === 1 && await side.getByRole('link').count() === 32 && await side.getByRole('heading').count() === 6, 'the menu beside the page');
  // And their own sign-in, beside "Sign out" (D-151).
  expect(await side.getByRole('link').last().innerText() === words.en.staffKeys.title, 'the own sign-in is not the last link beside the page');
  expect(await wide.locator('nav.bottom-bar').isVisible() === false, 'a bar at the bottom of a wide screen');
  expect(await side.locator('[aria-current=page]').innerText() === words.en.admin.navBills, 'the open page is not marked');
  const [menuBox, pageBox] = [await side.boundingBox(), await main(wide).boundingBox()];
  expect(menuBox.x + menuBox.width <= pageBox.x, 'the groups do not stand beside the page');
  await accessible(wide, 'bills on a wide screen (en)');
  await wide.setViewportSize({ width: 1280, height: 720 });
  await wide.goto(`${BASE}/en/admin/audit`, { waitUntil: 'networkidle' });
  for (const [part, what] of [[side.locator('[aria-current=page]'), 'the open page'], [side.getByRole('button', { name: words.en.admin.signOut }), '"Sign out"']]) {
    await wide.waitForTimeout(100);
    const box = await part.boundingBox();
    expect(box && box.y >= 0 && box.y + box.height <= 720, `${what} is out of sight on a low laptop: ${JSON.stringify(box)}`);
  }
  await shot(wide, 'menu-wide');
  await wide.context().close();
  console.log('4 on a wide screen the 30 pages stand beside the page in their groups, and there is no bar');

  // 5. Another role; and nothing that waits.
  python('db.execute(delete(OpsAlert).where(OpsAlert.key == "demo:staff-on-a-phone"))\ndb.execute(delete(RestrictedTerm).where(RestrictedTerm.reason == "demo"))');
  role('finance');
  try {
    await staff.goto(`${BASE}/en/admin`, { waitUntil: 'networkidle' });
    const { waiting, goal } = await today();
    expect(goal === null && waiting.every((list) => ['orders', 'alerts', 'bills'].includes(list.key)), `finance is told of ${JSON.stringify(waiting)}`);
    if (!waiting.length) await main(staff).getByText(words.en.today.nothing).waitFor();
    expect(await main(staff).locator('section[aria-labelledby=goal]').count() === 0, 'the goal is shown to finance');
    expect(same(await bar.getByRole('link').allInnerTexts(), [m.today, m.bar_orders, m.bar_money, m.more]), 'the bar of finance');
    await bar.getByRole('link', { name: m.more, exact: true }).tap();
    await staff.waitForURL(`${BASE}/en/admin/more`);
    expect(same(await main(staff).locator('section a').evaluateAll((links) => links.map((link) => new URL(link.href).pathname.replace('/en/admin/', ''))), ['orders', 'bills', 'fees', 'exports', 'dashboard', 'ops', 'audit', 'rules', 'amharic']), 'the pages of finance');
    // The page of an application is refused as before, whatever the menu shows.
    expect((await call('GET', '/api/v1/admin/sellers?review_state=pending')).status === 403, 'finance may read the applications');
    console.log(`5 finance has its own ${waiting.length} lists, 9 pages, no goal${waiting.length ? '' : '; nothing waits, and the page says so'}`);
  } finally {
    role('super_admin');
  }
  // The application goes, so that no later journey finds it.
  expect((await call('POST', `/api/v1/admin/sellers/${applied.body.id}/reject`, { reason: 'A demo application (DEMO).' })).status === 200, 'refusing the demo application');
  nothingElseWentWrong([...Array.from({ length: refused }, () => ['staff', 401]), ['staff', 403]]);
} finally {
  await browser.close();
}
