// How far MarkX is from its first real customers (D-162), against a running API (8000) and web
// app (3000) filled by scripts/seed_demo.py (DEMO data), on a phone of 360 pixels:
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/before-customers.mjs [screenshot-folder]
//
// 1. The first goal on "Today" leads to the page, and so does "More". The twelve marks stand
//    there in both languages, each done, not done or not known as the API says, in words; each
//    that is not done has a next step, and its page opens.
// 2. What MarkX reads itself has no button. What only the founder can say has one: a short
//    note, and then the name and the day beside it, also after the page is loaded again.
// 3. A note that looks like a password or a number is refused in words, and what was typed stays.
// 4. It can be taken back, after a question; both stand in the record of actions.
// 5. A connection that breaks: the note stays, and once more is once.
// 6. It fits 320 pixels and letters twice as large, and nobody but the super administrator
//    sees it. Nothing that was said stays behind.
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, connection, expect, fits, letters, main, nothingElseWentWrong, PHONE, same, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const [shots] = process.argv.slice(2);
const secret = process.env.MARKX_DEMO_TOTP_SECRET;
expect(secret, 'MARKX_DEMO_TOTP_SECRET is not set (the secret that seed_demo.py prints)');
const LANGS = ['en', 'am'];
const words = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const w = words.en.launch;
const PATH = '/api/v1/admin/before-customers';
const NOTE = 'EXAMPLE NOTE: a lawyer answered by letter (DEMO).';

function role(name) {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys
from sqlalchemy import select, update
from markx.accounts.models import StaffMember, User
from markx.core.db import session_scope
with session_scope() as db:
    db.execute(update(StaffMember).where(StaffMember.user_id == select(User.id).where(User.phone == "+251911000900").scalar_subquery()).values(role=sys.argv[1]))`, name], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the role: ${done.stderr.slice(-700)}`);
}

const browser = await chromium.launch();
try {
  const context = await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) });
  const staff = await context.newPage();
  watch(staff, 'staff');
  const refused = await signInStaff(staff, secret);
  const call = caller(staff);
  const marks = async () => (await call('GET', PATH)).body;
  const card = (number) => main(staff).locator(`[data-mark="${number}"]`);
  const open = (lang = 'en') => staff.goto(`${BASE}/${lang}/admin/before-customers`, { waitUntil: 'networkidle' });
  const shot = async (name, lang) => {
    if (!shots) return;
    await staff.addStyleTag({ content: '.bottom-bar { position: static !important; }' });
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await staff.setViewportSize(size);
      await staff.waitForTimeout(150);
      await staff.screenshot({ path: `${shots}/before-customers-${name}-${device}-${lang}.png`, fullPage: true });
    }
  };
  for (const { key, at } of (await marks()).marks.flatMap((mark) => mark.said)) if (at) await call('DELETE', `${PATH}/${key}?at=${encodeURIComponent(at)}`);

  // 1. The way there, and the twelve marks.
  for (const lang of [...LANGS].reverse()) {
    await staff.goto(`${BASE}/${lang}/admin`, { waitUntil: 'networkidle' });
    await main(staff).getByRole('link', { name: words[lang].launch.open }).waitFor();
    await accessible(staff, `"Today" with the way to the marks (${lang})`);
    await shot('today', lang);
  }
  await main(staff).locator('section[aria-labelledby=goal]').getByRole('link', { name: w.open }).tap();
  await staff.waitForURL(`${BASE}/en/admin/before-customers`);
  await staff.getByRole('heading', { name: w.title, level: 1 }).waitFor();
  await staff.goto(`${BASE}/en/admin/more`, { waitUntil: 'networkidle' });
  await main(staff).getByRole('link', { name: w.title }).tap();
  await staff.waitForURL(`${BASE}/en/admin/before-customers`);
  const ways = new Set();
  for (const lang of LANGS) {
    const l = words[lang].launch;
    await open(lang);
    const known = await marks();
    expect(known.marks.length === 12 && known.done === known.marks.filter((mark) => mark.state === 'done').length, `the marks: ${JSON.stringify(known)}`);
    expect((await main(staff).locator('[data-done]').innerText()) === l.count.replace('{done}', known.done).replace('{of}', 12), 'how many are done');
    for (const mark of known.marks) {
      const text = await card(mark.number).innerText();
      expect(text.includes(l[`mark_${mark.number}`]) && text.includes(l[mark.state]), `mark ${mark.number} says "${text}" and is ${mark.state}`);
      expect(same(await card(mark.number).locator('[data-fact]').evaluateAll((all) => all.map((one) => [one.dataset.fact, one.dataset.yes])), mark.facts.map((fact) => [fact.key, String(fact.yes)])), `what MarkX reads for mark ${mark.number}`);
      expect((await card(mark.number).locator('[data-next]').count()) === (mark.state === 'done' ? 0 : 1), `the next step of mark ${mark.number}`);
      if (mark.next) expect(text.includes(l.next), `mark ${mark.number} does not say what comes next`);
      // What MarkX reads itself has no button: there is one for each thing to say, and no more.
      expect((await card(mark.number).getByRole('button').count()) === mark.said.length, `the buttons of mark ${mark.number}`);
      for (const link of await card(mark.number).getByRole('link').all()) ways.add(await link.getAttribute('href'));
    }
    await accessible(staff, `the twelve marks (${lang})`);
    await shot('marks', lang);
  }
  expect(ways.size >= 4, `only ${[...ways]} to open`);
  for (const way of ways) {
    await staff.goto(`${BASE}${way}`, { waitUntil: 'networkidle' });
    expect(await main(staff).getByRole('heading', { level: 1 }).count() === 1 && !(await main(staff).innerText()).includes(words.en.admin.notAllowed), `${way} does not open`);
  }
  console.log(`1 from "Today" and "More" to the twelve marks, in both languages: ${(await marks()).done} done; ${ways.size} next steps open their page`);

  // 2. Only the founder can say it: one press, a short note, and the name and the day stay.
  await open();
  const legal = card(1);
  expect(await legal.getAttribute('data-state') === 'not_known', 'the legal questions are answered already');
  await legal.getByRole('button', { name: w.say }).tap();
  const note = legal.getByLabel(w.note);
  await note.waitFor();
  expect(await note.evaluate((field) => field === document.activeElement), 'the keyboard does not stand in the note');
  // "Not now" closes it, and the keyboard stands where it was.
  await legal.getByRole('button', { name: w.formBack }).tap();
  await staff.waitForFunction((label) => document.activeElement?.getAttribute('aria-label')?.startsWith(label), w.say);

  // 3. No secret and no number.
  await legal.getByRole('button', { name: w.say }).tap();
  for (const wrong of ['the number is 0911 00 09 00', 'opened with Example9Example9Example9']) {
    await note.fill(wrong);
    await legal.getByRole('button', { name: w.sayIt }).tap();
    await legal.getByText(words.en.apiErrors.launch_note_secret).waitFor();
    expect(await note.inputValue() === wrong, 'what was typed is gone');
    await staff.waitForTimeout(1_100);
  }
  await accessible(staff, 'a note that is refused');
  await staff.setViewportSize({ width: 320, height: 800 });
  await fits(staff, 'a note that is refused, 320 pixels');
  await staff.setViewportSize(PHONE.viewport);
  expect((await marks()).marks[0].said[0].at === null, 'a refused note was kept');

  // 5. The connection breaks: the note stays; the second press says it once.
  await note.fill(NOTE);
  connection.drop();
  await staff.route(`**${PATH}/legal`, (route) => route.abort('connectionfailed'));
  await legal.getByRole('button', { name: w.sayIt }).tap();
  await legal.getByRole('alert').waitFor();
  expect(await note.inputValue() === NOTE, 'the note is gone with the connection');
  await staff.unroute(`**${PATH}/legal`);
  connection.back();
  await staff.waitForTimeout(1_100);
  await legal.getByRole('button', { name: w.sayIt }).tap();
  await legal.locator('[data-said=legal]').waitFor();
  const said = (await marks()).marks[0];
  expect(said.state === 'done' && said.said[0].note === NOTE && said.next === null, `the mark after it was said: ${JSON.stringify(said)}`);
  await staff.waitForFunction(() => document.querySelector('[data-mark="1"]')?.dataset.state === 'done');
  // Whoever goes by keyboard or by ear stands in the same card, and not at the top of the page.
  const sameCard = () => staff.waitForFunction(() => document.activeElement?.closest('[data-mark="1"]') && document.activeElement !== document.body, null, { timeout: 10_000 });
  await sameCard();
  // The name and the day, also for whoever loads the page again; and the same once more is no second.
  for (const lang of LANGS) {
    await open(lang);
    const text = await legal.innerText();
    expect(text.includes(NOTE) && text.includes(said.said[0].by) && /20\d\d/.test(text), `what was said stands as "${text}"`);
    await accessible(staff, `a mark that was said (${lang})`);
    await shot('said', lang);
  }
  await call('PUT', `${PATH}/legal`, { note: NOTE });
  expect((await call('PUT', `${PATH}/rules`, { note: NOTE })).status === 422, 'somebody can tick what MarkX reads itself');
  const recorded = async (action) => (await call('GET', `/api/v1/admin/audit-log?action=${action}&limit=50`)).body.filter((entry) => entry.target_id === 'legal' && JSON.stringify(entry).includes(NOTE)).length;
  const before = await recorded('launch.taken_back');
  console.log('2, 3 and 5 said with a short note; a password and a number are refused in words, and nothing typed is lost, also when the connection breaks; the name and the day stay');

  // 4. Taken back, after a question.
  await open();
  await legal.getByRole('button', { name: w.takeBack }).tap();
  await legal.getByText(w.takeBackAsk).waitFor();
  await accessible(staff, 'the question before it is taken back');
  await legal.getByRole('button', { name: w.leaveIt }).tap();
  await legal.getByRole('button', { name: w.takeBack }).tap();
  await legal.locator('[data-cancel-yes]:enabled').tap();
  await staff.waitForFunction(() => document.querySelector('[data-mark="1"]')?.dataset.state === 'not_known');
  await sameCard();
  expect((await marks()).marks[0].said[0].at === null, 'it is not taken back');
  expect(await recorded('launch.taken_back') === before + 1 && await recorded('launch.said') >= 1, 'the record of actions does not have both');
  await staff.goto(`${BASE}/en/admin/audit`, { waitUntil: 'networkidle' });
  await main(staff).getByText('launch.taken_back').first().waitFor();
  console.log('4 taken back after a question; both stand in the record of actions');

  // 6. The smallest phone, large letters, and another role.
  for (const lang of LANGS) {
    await open(lang);
    await staff.setViewportSize({ width: 320, height: 640 });
    await accessible(staff, `the twelve marks (${lang}), 320 pixels`);
    await staff.setViewportSize(PHONE.viewport);
    await letters(staff, 2);
    await fits(staff, `the twelve marks (${lang}), letters twice as large`);
    await letters(staff, 1);
    await card(8).getByRole('button', { name: words[lang].launch.say }).tap();
    await card(8).getByLabel(words[lang].launch.note).fill('EXAMPLE (DEMO)');
    await accessible(staff, `the note (${lang})`);
    await shot('note', lang);
  }
  role('finance');
  try {
    await open();
    await main(staff).getByText(words.en.admin.notAllowed).waitFor();
    expect(await main(staff).locator('[data-mark]').count() === 0, 'finance sees the marks');
    expect((await call('GET', PATH)).status === 403 && (await call('PUT', `${PATH}/legal`, { note: NOTE })).status === 403, 'finance may read or say it');
  } finally {
    role('super_admin');
  }
  expect((await marks()).marks.every((mark) => mark.said.every((one) => one.at === null)), 'something that was said stays behind');
  console.log('6 it fits 320 pixels and letters twice as large; another role is refused in words; nothing stays behind');
  nothingElseWentWrong([...Array(refused).fill(['staff', 401]), ...Array(2).fill(['staff', 422]), ['staff', 422], ['staff', 403], ['staff', 403]]);
} finally {
  await browser.close();
}
