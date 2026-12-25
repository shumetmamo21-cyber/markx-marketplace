// Somebody whose mother tongue is Amharic reads every Amharic text of MarkX (D-157), against
// a running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/amharic-reading.mjs [screenshot-folder]
//   MARKX_BROWSER=chromium|webkit|firefox, MARKX_PHONE=small-and-slow: as main-journeys.mjs
//
// 1. The super administrator finds the page in the menu, and makes a link for a reader. It is
//    shown once, copied, and never again.
// 2. The reader has only a phone and no account. They open the link: it is out of the address
//    at once. They read: "Right" goes on to the next text; a better text that lost what stands
//    in curly brackets is told so while it is written, and cannot be sent.
// 3. The network breaks: the text says so where it stands, and "Try again" sends it. One breaks
//    off when the reader is on another page already: it is kept there, also when the page is
//    closed, and sent again. What is only written survives a change of the language.
// 4. On another day, without the link in the address: the same place, in both languages.
// 5. Nothing else of MarkX opens with the link.
// 6. The super administrator sees the old and the new text one above the other, takes one and
//    leaves one, and thinks again. Nothing on MarkX has changed.
// 7. The link is ended: the reader is told so, on the page that was open too.
//
// 8. What the pages weigh (D-084).
//
// It leaves a few readings in the demo data; it can run again.
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, connection, expect, fits, letters, main, nothingElseWentWrong, signInStaff, until, watch, weigh, weightOf } from './phone.mjs';

const engines = createRequire(import.meta.url)('playwright');
const ENGINE = process.env.MARKX_BROWSER || 'chromium';
const SLOW = process.env.MARKX_PHONE === 'small-and-slow';
const [shots] = process.argv.slice(2);
const secret = process.env.MARKX_DEMO_TOTP_SECRET;
expect(secret, 'MARKX_DEMO_TOTP_SECRET is not set (the secret that seed_demo.py prints)');
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const [en, am] = [words.en.reading, words.am.reading];
const NAME = `Reader ${randomInt(100, 1000)} (DEMO)`;
const button = (part, name) => part.getByRole('button', { name, exact: true });
const said = (words_, values) => Object.entries(values).reduce((text, [name, value]) => text.replace(`{${name}}`, value), words_);

const DEVICE = SLOW ? { viewport: { width: 320, height: 568 }, hasTouch: true, isMobile: true }
  : ENGINE === 'webkit' ? engines.devices['iPhone 13']
    : ENGINE === 'firefox' ? { viewport: { width: 360, height: 780 }, hasTouch: true }
      : { viewport: { width: 360, height: 780 }, hasTouch: true, isMobile: true };
const DESK = { viewport: { width: 1280, height: 900 }, hasTouch: false, isMobile: false };
const browser = await engines[ENGINE].launch();
const opened = async (who, more = {}) => {
  const context = await browser.newContext({ ...(who === 'reader' ? DEVICE : ENGINE === 'firefox' ? { viewport: DESK.viewport } : DESK), ...(shots ? { deviceScaleFactor: 2 } : {}), ...more });
  // Only Chromium lets a journey read what was copied.
  if (ENGINE === 'chromium') await context.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: BASE });
  if (SLOW) context.setDefaultTimeout(60_000);
  const page = await context.newPage();
  watch(page, who);
  if (SLOW && who === 'reader') await (await context.newCDPSession(page)).send('Emulation.setCPUThrottlingRate', { rate: 6 });
  return page;
};
/** One screen of it, on a phone's and on a desktop's screen; whole pages of texts are long. */
const shot = async (page, picture, lang, at) => {
  if (!shots) return;
  await page.waitForTimeout(1_100);
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', DEVICE.viewport]]) {
    await page.setViewportSize(size);
    if (at) await at.evaluate((element) => element.scrollIntoView({ block: 'center' }));
    await page.waitForTimeout(150);
    await page.screenshot({ path: `${shots}/amharic-${picture}-${device}-${lang}.png` });
  }
};
const progress = async (page) => Number((await main(page).locator('[data-progress]').first().getAttribute('data-progress')).split('/')[0]);
const unread = (page) => main(page).locator('[data-text][data-said=no]');
const card = (page, hash) => main(page).locator(`[data-text="${hash}"]`);

try {
  // 1. The link.
  const boss = await opened('staff');
  await signInStaff(boss, secret);
  await boss.getByRole('navigation').getByRole('link', { name: words.en.admin.navReading, exact: true }).first().click();
  await boss.waitForURL(`${BASE}/en/admin/amharic`);
  await main(boss).getByRole('heading', { name: en.chapters }).waitFor();
  const links = main(boss).locator('[data-reader-links]');
  await links.getByLabel(en.linkName).fill(NAME);
  await button(links, en.linkMake).click();
  await until(boss, (text) => document.activeElement?.textContent === text, said(en.linkOnce, { name: NAME }), 'after making a link the keyboard is not at its words');
  const link = (await links.locator('[data-reader-link]').innerText()).trim();
  expect(new RegExp(`^${BASE}/am/reading#[0-9a-f]{64}$`).test(link), `a reader's link: ${link}`);
  if (ENGINE === 'chromium') {
    await button(links, en.linkCopy).click();
    await links.getByText(en.linkCopied, { exact: true }).waitFor();
    expect(await boss.evaluate(() => navigator.clipboard.readText()) === link, 'what was copied is not the link');
  }
  await accessible(boss, 'Amharic to read, a link shown (en)');
  for (const lang of ['en', 'am']) {
    await boss.goto(`${BASE}/${lang}/admin/amharic`);
    await main(boss).getByRole('heading', { name: words[lang].reading.chapters }).waitFor();
    expect(await main(boss).locator('[data-reader-link]').count() === 0, 'the link is shown again');
    await accessible(boss, `Amharic to read (${lang})`);
    await shot(boss, 'staff', lang);
    await boss.setViewportSize({ width: 1280, height: 900 });
  }
  console.log('1 the super administrator finds "Amharic to read" in the menu and makes a link for a reader: copied, and shown once');

  // 2. The reader.
  const reader = await opened('reader');
  await reader.goto(link);
  await main(reader).getByText(said(am.linkFor, { name: NAME }).split('{date}')[0].trim(), { exact: false }).waitFor();
  expect(!reader.url().includes('#'), `the link stays in the address: ${reader.url()}`);
  await accessible(reader, 'the reader\'s page (am)');
  await shot(reader, 'reader', 'am');
  await reader.goto(`${BASE}/en/reading`);
  await main(reader).getByRole('heading', { name: en.chapters }).waitFor();
  await accessible(reader, 'the reader\'s page (en)');
  await shot(reader, 'reader', 'en');
  await reader.setViewportSize(DEVICE.viewport);
  const before = await progress(reader);
  await main(reader).locator('[data-go-on]').tap();
  await reader.waitForURL(/\/en\/reading\?chapter=\d+$/);
  await unread(reader).first().waitFor();
  const first = await unread(reader).first().getAttribute('data-text');
  const second = await unread(reader).nth(1).getAttribute('data-text');
  await button(card(reader, first), en.right).tap();
  await card(reader, first).getByText(en.saidRight).waitFor();
  await until(reader, (hash) => document.activeElement?.closest('[data-text]')?.getAttribute('data-text') === hash, second, 'after "Right" the next text is not the one that is read');
  // One with something in curly brackets.
  const filled = await main(reader).locator('[data-text][data-said=no]').evaluateAll((all) => all.find((one) => /\{\w+\}/.test(one.querySelector('[data-amharic]').textContent))?.dataset.text ?? null);
  const chapter = Number(new URL(reader.url()).searchParams.get('chapter'));
  let better = filled;
  if (!better) {
    // The chapter has none left: the next ones do.
    for (let number = chapter + 1; !better; number += 1) {
      await reader.goto(`${BASE}/en/reading?chapter=${number}`);
      await main(reader).locator('[data-text]').first().waitFor();
      better = await main(reader).locator('[data-text][data-said=no]').evaluateAll((all) => all.find((one) => /\{\w+\}/.test(one.querySelector('[data-amharic]').textContent))?.dataset.text ?? null);
    }
  }
  const here = card(reader, better);
  const was = await here.locator('[data-amharic]').innerText();
  const mark = /\{\w+\}/.exec(was)[0];
  await button(here, en.write).tap();
  const area = here.getByLabel(en.better, { exact: true });
  expect(await area.inputValue() === was && await area.evaluate((element) => element === document.activeElement), 'the box does not begin with the text, or is not where one types');
  expect(await button(here, en.save).isDisabled(), 'the same text can be sent');
  await area.fill(was.replaceAll(mark, ''));
  await here.getByRole('status').getByText(said(en.bracketsMissing, { names: mark }), { exact: false }).waitFor();
  expect(await button(here, en.save).isDisabled(), 'a text without its brackets can be sent');
  await accessible(reader, 'a better text without its brackets (en)');
  await shot(reader, 'brackets', 'en', here);
  await reader.setViewportSize(DEVICE.viewport);
  await area.fill(`${was} ደህና`);
  await button(here, en.save).tap();
  await here.locator('[data-better]').getByText(`${was} ደህና`).waitFor();
  await until(reader, (hash) => document.querySelector(`[data-text="${hash}"]`)?.getAttribute('aria-busy') === 'false', better, 'the better text is still on its way');
  console.log('2 a reader without an account opens the link on a phone: it is out of the address, "Right" goes on to the next text, and a text without its curly brackets is told so while it is written');

  // 3. The network breaks.
  const third = await unread(reader).first().getAttribute('data-text');
  await reader.route('**/api/v1/reading/texts/*', (route) => { connection.drop(); return route.abort('connectionfailed'); }, { times: 1 });
  await button(card(reader, third), en.right).tap();
  await card(reader, third).getByRole('alert').waitFor();
  expect(await card(reader, third).getAttribute('data-said') === 'no', 'a text that did not arrive counts as read');
  await card(reader, third).getByText(en.notArrived, { exact: false }).waitFor();
  // A change of it that is given up takes nothing away.
  await button(card(reader, third), en.change).tap();
  await button(card(reader, third), en.cancel).tap();
  connection.back();
  await card(reader, third).getByRole('button', { name: words.en.errors.tryAgain }).tap();
  await card(reader, third).getByText(en.saidRight).waitFor();
  await until(reader, (hash) => document.querySelector(`[data-text="${hash}"]`)?.getAttribute('aria-busy') === 'false', third, 'the text is still on its way');
  console.log('3 the network broke: the text says so where it stands, and "Try again" sends it; an answer that breaks off after the reader went on is not lost, nor what is only written');

  // And while the reader is already in the next chapter; and what is only written.
  const fourth = await unread(reader).first().getAttribute('data-text');
  const now = reader.url();
  const lost = `${await card(reader, fourth).locator('[data-amharic]').innerText()} ቀርፋፋ`;
  let cutOff;
  const gone = new Promise((done) => { cutOff = done; });
  await reader.route('**/api/v1/reading/texts/*', async (route) => { await gone; connection.drop(); await route.abort('connectionfailed'); }, { times: 1 });
  await button(card(reader, fourth), en.write).tap();
  await card(reader, fourth).getByLabel(en.better, { exact: true }).fill(lost);
  await button(card(reader, fourth), en.save).tap();
  await card(reader, fourth).getByText(en.sending).waitFor();
  await main(reader).getByRole('link', { name: en.toChapters }).first().tap();
  await main(reader).getByRole('heading', { name: en.chapters }).waitFor();
  cutOff();
  const behind = main(reader).locator('[data-left-behind]');
  await behind.getByText(said(en.unsent, { count: 1 })).waitFor();
  await accessible(reader, 'an answer that did not arrive, on another page (en)');
  connection.back();
  await reader.reload(); // the phone was put away meanwhile
  await button(behind, en.sendAgain).tap();
  await behind.waitFor({ state: 'detached' });
  await until(reader, (wanted) => document.querySelector('[data-progress]')?.getAttribute('data-progress').startsWith(`${wanted}/`), before + 4, 'the answer that was sent again is not counted');
  await reader.goto(now);
  await card(reader, fourth).locator('[data-better]').getByText(lost).waitFor();
  const fifth = await unread(reader).first().getAttribute('data-text');
  await button(card(reader, fifth), en.write).tap();
  await card(reader, fifth).getByLabel(en.better, { exact: true }).fill('ግማሽ');
  await reader.goto(now.replace('/en/', '/am/'));
  expect(await card(reader, fifth).getByLabel(am.better, { exact: true }).inputValue() === 'ግማሽ', 'what was written is lost with the language');
  await button(card(reader, fifth), am.cancel).tap();
  await reader.goto(now);
  await unread(reader).first().waitFor();

  // 4. Another day.
  const place = reader.url();
  const next = await unread(reader).first().getAttribute('data-text');
  await reader.goto(`${BASE}/am/reading`);
  await main(reader).getByRole('heading', { name: am.chapters }).waitFor();
  expect(await progress(reader) === before + 4, `read: ${await progress(reader)}, before ${before}`);
  await reader.goto(place.replace('/en/', '/am/'));
  await until(reader, (hash) => document.activeElement?.closest('[data-text]')?.getAttribute('data-text') === hash, next, 'the reader does not go on at the same place');
  await accessible(reader, 'a chapter (am)');
  await shot(reader, 'chapter', 'am', card(reader, next));
  await button(card(reader, next), am.write).click();
  await card(reader, next).getByLabel(am.better, { exact: true }).fill('{ስም} ጽሑፍ');
  await card(reader, next).getByRole('status').filter({ hasText: /\S/ }).waitFor();
  await shot(reader, 'brackets', 'am', card(reader, next));
  await button(card(reader, next), am.cancel).click();
  await reader.setViewportSize(DEVICE.viewport);
  if (ENGINE === 'chromium') {
    await letters(reader, 2);
    await fits(reader, 'a chapter with letters twice as large (am)');
    await letters(reader, 1);
  }
  await reader.goto(place);
  await unread(reader).first().waitFor();
  await shot(reader, 'chapter', 'en', card(reader, next));
  await reader.setViewportSize(DEVICE.viewport);
  // And one to leave.
  await button(card(reader, next), en.write).tap();
  const plain = await card(reader, next).locator('[data-amharic]').innerText();
  await card(reader, next).getByLabel(en.better, { exact: true }).fill(`${plain} ሌላ`);
  await button(card(reader, next), en.save).tap();
  await until(reader, (hash) => document.querySelector(`[data-text="${hash}"]`)?.getAttribute('aria-busy') === 'false', next, 'the better text is still on its way');
  console.log('4 on another day the page opens at the same place, in both languages, also with letters twice as large');

  // 5. Nothing else opens.
  const asReader = caller(reader);
  for (const path of ['/api/v1/me', '/api/v1/admin/amharic', '/api/v1/admin/amharic/corrections', '/api/v1/admin/today', '/api/v1/me/orders']) {
    const { status } = await asReader('GET', path);
    expect(status === 401, `${path} answers a reader ${status}`);
  }
  await reader.goto(`${BASE}/en/admin/amharic`);
  await reader.waitForURL(/\/en\/admin\/sign-in/);
  console.log('5 nothing else of MarkX opens with the link');

  // 6. The founder decides.
  await boss.goto(`${BASE}/en/admin/amharic`);
  await main(boss).getByRole('link', { name: new RegExp(`^${en.correctionsWait.split('{')[0]}`) }).click();
  await boss.waitForURL(`${BASE}/en/admin/amharic/corrections`);
  const mine = (text) => main(boss).locator('[data-correction]').filter({ hasText: NAME }).filter({ hasText: text });
  for (const lang of ['am', 'en']) {
    await boss.goto(`${BASE}/${lang}/admin/amharic/corrections`);
    await mine(`${was} ደህና`).waitFor();
    await accessible(boss, `the corrections (${lang})`);
    await shot(boss, 'corrections', lang, mine(`${was} ደህና`));
    await boss.setViewportSize({ width: 1280, height: 900 });
  }
  await button(mine(`${was} ደህና`), en.take).click();
  await mine(`${was} ደህና`).getByText(en.saidTaken).waitFor();
  await button(mine(`${plain} ሌላ`), en.take).click();
  await mine(`${plain} ሌላ`).getByText(en.saidTaken).waitFor();
  await button(mine(`${plain} ሌላ`), en.leave).click();
  await mine(`${plain} ሌላ`).getByText(en.saidLeft).waitFor();
  await main(boss).getByRole('link', { name: en.taken, exact: true }).click();
  await boss.waitForURL(/state=taken/);
  await mine(`${was} ደህና`).waitFor();
  expect(await mine(`${plain} ሌላ`).count() === 0, 'a correction that was left stands among those that were taken');
  await main(boss).getByRole('link', { name: en.left, exact: true }).click();
  await boss.waitForURL(/state=left/);
  await mine(`${plain} ሌላ`).waitFor();
  console.log('6 the old and the new text stand one above the other: one is taken, one is left after a second thought');

  // 8. The weight, while the link still opens them.
  if (ENGINE === 'chromium' && !SLOW) {
    const place_ = (address) => address.replace(BASE, '');
    const weights = [];
    for (const [page, path] of [[reader, '/am/reading'], [reader, place_(place)], [boss, '/en/admin/amharic'], [boss, '/en/admin/amharic/corrections']]) {
      weights.push(await weigh(browser, await page.context().storageState(), path));
    }
    console.log(`8 before pictures: ${weights.map(weightOf).join('; ')}`);
    for (const one of weights) expect(one.all <= 210 && one.script <= 170, `over its ceiling: ${weightOf(one)}`);
  }

  // 7. The end of the link.
  await reader.goto(place);
  await unread(reader).first().waitFor();
  await boss.goto(`${BASE}/en/admin/amharic`);
  await main(boss).getByRole('button', { name: `${en.linkEnd}: ${NAME}` }).click();
  await main(boss).locator('[data-reader=over]').filter({ hasText: NAME }).first().waitFor();
  await button(unread(reader).first(), en.right).tap();
  await main(reader).getByRole('alert').filter({ hasText: en.linkEnded }).waitFor();
  for (const lang of ['am', 'en']) {
    await reader.goto(`${BASE}/${lang}/reading#${link.split('#')[1]}`);
    await reader.reload();
    await main(reader).getByText(words[lang].reading.linkEnded).waitFor();
    await accessible(reader, `a link that was ended (${lang})`);
    await shot(reader, 'ended', lang);
    await reader.setViewportSize(DEVICE.viewport);
  }
  // A new one, opened in the same tab.
  await boss.bringToFront();
  await main(boss).locator('[data-reader-links]').getByLabel(en.linkName).fill(NAME);
  await button(main(boss).locator('[data-reader-links]'), en.linkMake).click();
  const newer = (await main(boss).locator('[data-reader-link]').innerText()).trim();
  await reader.goto(newer);
  await main(reader).getByRole('heading', { name: am.chapters }).waitFor();
  expect(!reader.url().includes('#'), `the new link stays in the address: ${reader.url()}`);
  await main(boss).getByRole('button', { name: `${en.linkEnd}: ${NAME}` }).click();
  await until(boss, (text) => document.activeElement?.textContent === text, said(en.linkEndedFor, { name: NAME }), 'after ending a link the keyboard is not at its words');
  console.log('7 the link is ended: the open page says so, and so does the link; a new one opens in the same tab');

  const refused = Array.from({ length: 20 }, () => ['reader', 401]);
  nothingElseWentWrong([...refused, ['staff', 401], ['staff', 401]]);
  console.log('reading the Amharic: all steps passed');
} finally {
  await browser.close();
}
