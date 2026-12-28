// The rules of MarkX, in the founder's own words (D-153), against a running API (8000) and web
// app (3000) filled by scripts/seed_demo.py (DEMO data), on a phone of 360 pixels:
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/rules.mjs [screenshot-folder]
//
// 1. Before anything is published: no page, no link at the foot, in Help or for a new account,
//    no question to a shop.
// 2. The super administrator finds the four drafts, reads the gaps for the lawyer, and cannot
//    publish them. They write one with the buttons for a heading and a list, save it, read it
//    as everybody will, and publish it after one more question.
// 3. Everybody reads it, with its day and version; the links are there. Somebody who makes an
//    account reads one sentence. A shop that is there already is asked, goes on selling, and
//    accepts; one that applies has to accept.
// 4. A second version waits for its day, and the first one stays readable.
// 5. The draft on A4 for the lawyer, without the bars of the page.
// 6. What the fullest pages weigh once all four are published: linked at the foot, or a shop asked (D-154).
// 7. The rules change while somebody fills in the form for an account, and for a shop: the page
//    says so, shows the new version, and keeps what was typed (D-155).
// 8. Everybody with an account is told of it once, in MarkX's own messages (D-155).
//
// It publishes, and what is published stays: it runs after the journeys that make accounts
// and shops. The texts in it are examples.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, fits, letters, main, nothingElseWentWrong, PHONE, same, SHOPS, signIn, signInStaff, watch, weigh, weightOf } from './phone.mjs';
import { choosePlace } from './place.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const [shots] = process.argv.slice(2);
const secret = process.env.MARKX_DEMO_TOTP_SECRET;
expect(secret, 'MARKX_DEMO_TOTP_SECRET is not set (the secret that seed_demo.py prints)');
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const r = words.en.rules;
const KINDS = ['buyers', 'shops', 'privacy', 'returns'];
const EXAMPLE = {
  en: { title: 'Who sells', text: 'EXAMPLE TEXT, not a real rule. The shop sells, **not MarkX**.', points: ['The shop sets the price.', 'You pay the shop.'] },
  am: { title: 'ማን ይሸጣል', text: 'የምሳሌ ጽሑፍ፣ እውነተኛ ደንብ አይደለም። የሚሸጠው ሱቁ ነው፣ **ማርክኤክስ አይደለም**።', points: ['ዋጋውን የሚወስነው ሱቁ ነው።', 'የሚከፍሉት ለሱቁ ነው።'] },
};
const written = (lang, more = '') => `# ${EXAMPLE[lang].title}\n\n${EXAMPLE[lang].text}\n\n${EXAMPLE[lang].points.map((point) => `- ${point}`).join('\n')}${more}`;
const addis = (days = 0) => new Date(Date.now() + (3 + 24 * days) * 3_600_000).toISOString().slice(0, 10);

const browser = await chromium.launch();
const opened = async (who, more = {}) => {
  const context = await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}), ...more });
  const page = await context.newPage();
  watch(page, who);
  return page;
};
const shot = async (page, picture, lang) => {
  if (!shots) return;
  await page.addStyleTag({ content: '.bottom-bar { position: static !important; }' });
  await page.waitForTimeout(1_100);
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(150);
    await page.screenshot({ path: `${shots}/rules-${picture}-${device}-${lang}.png`, fullPage: true });
  }
};
/** Checked at the widths of phones, and with letters twice as large. */
const checked = async (page, label) => {
  await accessible(page, label);
  await page.setViewportSize({ width: 320, height: 800 });
  await fits(page, `${label}, 320 pixels`);
  await page.setViewportSize(PHONE.viewport);
  await letters(page, 2);
  await fits(page, `${label}, letters twice as large`);
  await letters(page, 1);
};
const go = (page, lang, path) => page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
const foot = (page) => page.locator('footer a[href*="/rules/"]').evaluateAll((links) => links.map((link) => link.getAttribute('href')));

try {
  // 1. Before.
  const visitor = await opened('a visitor');
  for (const kind of KINDS) expect((await go(visitor, 'en', `/rules/${kind}`)).status() === 404, `${kind} has a page before it is published`);
  await go(visitor, 'en', '/help');
  expect(same(await foot(visitor), []), 'a link at the foot before anything is published');
  expect(!(await visitor.locator('#help-rules').count()), 'Help speaks of rules that are not published');
  await go(visitor, 'en', '/register');
  expect(!(await main(visitor).locator('a[href*="/rules/"]').count()), 'a sentence for a new account before anything is published');
  const owner = await opened('the shop');
  await go(owner, 'en', '/sign-in?next=/en/seller');
  await signIn(owner, SHOPS['merkato-mobile']);
  await owner.waitForURL(/\/en\/seller\/[0-9a-f-]+/);
  const [centre] = /\/seller\/[0-9a-f-]+/.exec(owner.url());
  await go(owner, 'en', centre);
  expect(!(await owner.locator('#ask-rules').count()), 'the shop is asked before anything is published');
  console.log('1 nothing is published: no page, no link, nobody is asked');

  // 2. Writing and publishing on a phone.
  const boss = await opened('the super administrator');
  const refusals = await signInStaff(boss, secret);
  const staff = caller(boss);
  for (const lang of ['am', 'en']) {
    await go(boss, lang, '/admin/more');
    await main(boss).getByRole('link', { name: words[lang].admin.navRules }).tap();
    await boss.waitForURL(`${BASE}/${lang}/admin/rules`);
    await boss.getByRole('heading', { level: 1, name: words[lang].rules.adminTitle }).waitFor();
    expect((await main(boss).getByText(words[lang].rules.stateNone).count()) === 4, `not four texts that are not published (${lang})`);
    await checked(boss, `the four texts (${lang})`);
    await shot(boss, 'staff', lang);
    await go(boss, lang, '/admin/rules/shops');
    await main(boss).locator('mark').first().waitFor();
    await checked(boss, `a first draft (${lang})`);
    await shot(boss, 'first-draft', lang);
    await boss.setViewportSize(PHONE.viewport);
  }
  const publish = main(boss).getByRole('button', { name: r.publish, exact: true });
  expect(await publish.isDisabled(), 'a first draft with gaps for the lawyer can be published');
  // As with a thumb: words, then the button for the line they stand in.
  const area = main(boss).locator('textarea');
  const sign = (name) => main(boss).getByRole('button', { name, exact: true }).tap();
  for (const [lang, name] of [['am', r.language_am], ['en', r.language_en]]) {
    await main(boss).getByRole('button', { name: new RegExp(`^${name}`) }).tap();
    const { title, text, points } = EXAMPLE[lang];
    await area.fill('');
    await area.pressSequentially(title);
    await sign(r.heading);
    await area.press('Enter');
    await area.pressSequentially(text);
    for (const point of points) {
      await area.press('Enter');
      await area.pressSequentially(point);
      await sign(r.point);
    }
    expect((await area.inputValue()) === `# ${title}\n${text}\n${points.map((point) => `- ${point}`).join('\n')}`, `what the buttons made: ${await area.inputValue()}`);
    const preview = main(boss).locator('section[aria-labelledby=preview]');
    await preview.getByRole('heading', { name: title }).waitFor();
    expect((await preview.getByRole('listitem').count()) === 2 && (await preview.locator('strong').count()) === 1, `the preview (${lang})`);
  }
  await main(boss).getByText(r.publishSaveFirst).waitFor();
  // A tap on a link takes nothing of it: it is there again, and the saved text too.
  await boss.getByRole('link', { name: r.back }).tap();
  await boss.waitForURL(`${BASE}/en/admin/rules`);
  await go(boss, 'en', '/admin/rules/shops');
  await main(boss).getByText(r.restored).waitFor();
  expect((await area.inputValue()) === `# ${EXAMPLE.en.title}\n${EXAMPLE.en.text}\n${EXAMPLE.en.points.map((point) => `- ${point}`).join('\n')}`, 'what was not saved is lost after a tap on a link');
  await checked(boss, 'what came back');
  expect(await publish.isDisabled(), 'what is not saved can be published');
  await sign(r.save);
  await main(boss).getByText(r.allSaved).waitFor();
  expect((await go(visitor, 'en', '/rules/shops')).status() === 404, 'saving published it');
  await publish.tap();
  await main(boss).getByRole('button', { name: r.publishNo }).tap();
  expect((await go(visitor, 'en', '/rules/shops')).status() === 404, '"Not now" published it');
  await publish.tap();
  await checked(boss, 'the last question before publishing');
  await shot(boss, 'publish', 'en');
  await boss.setViewportSize(PHONE.viewport);
  // Whoever goes on writing is not left with a question about another text.
  await area.press('End');
  await area.pressSequentially('!');
  expect(!(await main(boss).getByRole('button', { name: r.publishYes }).count()), 'the saved text can be published while another one stands on the screen');
  await area.press('Backspace');
  await publish.tap();
  await main(boss).getByRole('button', { name: r.publishYes }).tap();
  await main(boss).getByText(r.published).waitFor();
  await main(boss).locator('section[aria-labelledby=versions]').getByRole('link').first().waitFor();
  for (const kind of ['buyers', 'privacy', 'returns']) {
    const { body: draft } = await staff('GET', `/api/v1/admin/rules/${kind}`);
    const saved = await staff('PUT', `/api/v1/admin/rules/${kind}`, { body_en: written('en'), body_am: written('am'), revision: draft.revision });
    const done = await staff('POST', `/api/v1/admin/rules/${kind}/publish`, { revision: saved.body.revision, holds_from: addis() });
    expect(done.status === 200, `publishing ${kind}: ${JSON.stringify(done.body)}`);
  }
  console.log('2 the drafts have gaps and cannot be published; one is written with the buttons, saved, read and published on the phone');

  // 3. What everybody reads, and who is asked.
  for (const lang of ['am', 'en']) {
    await go(visitor, lang, '/help');
    expect(same(await foot(visitor), KINDS.map((kind) => `/${lang}/rules/${kind}`)), `the links at the foot (${lang}): ${await foot(visitor)}`);
    await visitor.locator('#help-rules').waitFor();
    await checked(visitor, `Help with the rules (${lang})`);
    await visitor.locator('footer').getByRole('link', { name: words[lang].rules.names.shops }).tap();
    await visitor.waitForURL(`${BASE}/${lang}/rules/shops`);
    await visitor.getByRole('heading', { level: 1, name: words[lang].rules.names.shops }).waitFor();
    await visitor.getByRole('heading', { level: 2, name: EXAMPLE[lang].title }).waitFor();
    await visitor.waitForLoadState('networkidle');
    await checked(visitor, `a published text (${lang})`);
    await shot(visitor, 'published', lang);
    await visitor.setViewportSize(PHONE.viewport);
    await go(visitor, lang, '/register');
    const links = await main(visitor).locator('form a[href*="/rules/"]').evaluateAll((found) => found.map((link) => link.getAttribute('href')));
    expect(same([...links].sort(), [`/${lang}/rules/buyers`, `/${lang}/rules/privacy`]), `the sentence for a new account (${lang}): ${links}`);
    await checked(visitor, `making an account (${lang})`);
    await shot(visitor, 'register', lang);
    await visitor.setViewportSize(PHONE.viewport);
  }
  await visitor.fill('input[name=name]', 'Demo Reader');
  await visitor.fill('input[name=email]', `demo-reader-${randomInt(1e9)}@example.com`);
  await visitor.fill('input[name=password]', 'demo-only-long-password-1');
  await main(visitor).locator('form button[type=submit]').tap();
  await visitor.waitForURL(`${BASE}/en/account`);
  // Applying to sell: the terms have to be accepted.
  for (const lang of ['am', 'en']) {
    await go(visitor, lang, '/seller');
    await main(visitor).locator('input[name=rules]').waitFor();
    await checked(visitor, `applying to sell (${lang})`);
    await shot(visitor, 'apply', lang);
    await visitor.setViewportSize(PHONE.viewport);
  }
  const apply = caller(visitor);
  const application = { kind: 'business', legal_name: 'Demo Reader PLC', trade_name: 'Demo Reader', tin: String(randomInt(1e9, 9e9)), contact_phone: `0918${String(randomInt(1e6)).padStart(6, '0')}`, shop_address: 'Bole, Addis Ababa' };
  const refused = await apply('POST', '/api/v1/seller/applications', application);
  expect(refused.status === 422 && refused.body.error.code === 'rules_not_accepted', `an application without the terms: ${JSON.stringify(refused.body)}`);
  for (const [field, value] of Object.entries(application)) if (field !== 'kind') await main(visitor).locator(`[name=${field}]`).fill(value);
  await choosePlace(main(visitor), 'Addis Ababa');
  await main(visitor).locator('input[name=rules]').tap();
  await main(visitor).getByRole('button', { name: words.en.seller.applySend }).tap();
  await visitor.waitForURL(/\/en\/seller\/[0-9a-f-]+$/);
  await main(visitor).getByRole('heading', { level: 1 }).waitFor();
  expect(!(await visitor.locator('#ask-rules').count()), 'a shop that accepted when it applied is asked again');
  // The shop that was there before.
  for (const lang of ['am', 'en']) {
    await go(owner, lang, centre);
    await owner.locator('#ask-rules').waitFor();
    await checked(owner, `the shop is asked (${lang})`);
    await shot(owner, 'shop-asked', lang);
    await owner.setViewportSize(PHONE.viewport);
  }
  expect(((await caller(owner)('GET', `/api/v1${centre}`)).body).status === 'active', 'the shop does not go on selling');
  const asked = [];
  for (const path of ['', '/store', '/listings/new', '/orders']) asked.push(await weigh(browser, await owner.context().storageState(), `/am${centre}${path}`));
  await owner.getByRole('button', { name: r.shopAccept }).tap();
  await owner.locator('#ask-rules').waitFor({ state: 'detached' });
  // Said where the question stood, and read out; gone on the next screen.
  const thanks = r.shopThanks.replace('{version}', '1');
  await owner.waitForFunction((said) => document.activeElement?.textContent === said, thanks);
  await accessible(owner, 'the terms are accepted');
  await main(owner).locator(`a[href$="${centre}/orders"]`).first().tap();
  await owner.waitForURL(`${BASE}/en${centre}/orders`);
  await owner.getByText(thanks).waitFor({ state: 'detached' });
  await owner.getByRole('main').getByRole('heading', { level: 1 }).waitFor();
  // Neither the question nor the line comes back: not on the same screen again, and not
  // with the back button from outside the Seller centre.
  await owner.goBack();
  await owner.waitForURL(`${BASE}/en${centre}`);
  await owner.locator('section[aria-labelledby=shop-now]').waitFor();
  await owner.waitForTimeout(500);
  expect(!(await owner.getByText(thanks).count()) && !(await owner.locator('#ask-rules').count()), 'the question or the line is back on the same screen');
  await owner.locator('header a[href="/en"]').first().tap();
  await owner.waitForURL(`${BASE}/en`);
  await owner.goBack();
  await owner.waitForURL(`${BASE}/en${centre}`);
  await owner.locator('section[aria-labelledby=shop-now]').waitFor();
  await owner.waitForTimeout(500);
  expect(!(await owner.locator('#ask-rules').count()), 'the back button brings the question again');
  await go(owner, 'en', centre);
  expect(!(await owner.locator('#ask-rules').count()), 'a shop that has accepted is asked again');
  await go(boss, 'en', `/admin/sellers/${centre.split('/').at(-1)}`);
  await main(boss).getByText('Terms for shops: version 1 accepted on').waitFor();
  console.log('3 everybody reads it; a new account reads one sentence; a new shop has to accept, and one that was there is asked and goes on selling');

  // 4. A second version, from tomorrow on.
  const { body: draft } = await staff('GET', '/api/v1/admin/rules/privacy');
  const saved = await staff('PUT', '/api/v1/admin/rules/privacy', { body_en: written('en', '\n\nMore.'), body_am: written('am', '\n\nተጨማሪ።'), revision: draft.revision });
  const second = await staff('POST', '/api/v1/admin/rules/privacy/publish', { revision: saved.body.revision, holds_from: addis(1) });
  expect(second.status === 200, `a second version: ${JSON.stringify(second.body)}`);
  for (const lang of ['am', 'en']) {
    await go(visitor, lang, '/rules/privacy');
    await main(visitor).getByRole('link', { name: words[lang].rules.readVersion.replace('{version}', '2') }).waitFor();
    expect((await main(visitor).locator('section[aria-labelledby=versions]').getByRole('link').count()) === 2, `the versions (${lang})`);
    await checked(visitor, `a text with a version to come (${lang})`);
    await shot(visitor, 'two-versions', lang);
    await visitor.setViewportSize(PHONE.viewport);
  }
  await main(visitor).getByRole('link', { name: r.readVersion.replace('{version}', '2') }).tap();
  await main(visitor).getByText('This version does not hold yet').waitFor();
  expect((await go(visitor, 'en', '/rules/privacy?version=9')).status() === 404, 'a version that never was has a page');
  console.log('4 a second version waits for its day; the first one holds and both are read');

  // 5. For the lawyer.
  await go(boss, 'en', '/admin/rules/returns/print');
  await checked(boss, 'the page to print');
  await shot(boss, 'print', 'en');
  await boss.emulateMedia({ media: 'print' });
  for (const part of ['header >> nth=0', '.bottom-bar', '[data-screen]']) {
    const found = boss.locator(part).first();
    expect(!(await found.count()) || !(await found.isVisible()), `${part} stands on paper`);
  }
  expect((await main(boss).locator('article:visible').count()) === 2, 'not both languages on paper');
  const paper = await boss.pdf({ preferCSSPageSize: true });
  const sizes = [...paper.toString('latin1').matchAll(/\/MediaBox\s*\[\s*0 0 ([\d.]+) ([\d.]+)/g)].map(([, width, height]) => [Math.round(width), Math.round(height)]);
  expect(sizes.length >= 2 && sizes.every(([width, height]) => Math.abs(width - 595) <= 1 && Math.abs(height - 842) <= 1), `not A4: ${JSON.stringify(sizes)}`);
  console.log(`5 the draft on ${sizes.length} pages of A4, both languages, without the bars of the page`);

  // 6. Most of what is weighed elsewhere is weighed before anything is published.
  const reader = await visitor.context().storageState();
  const offer = (await caller(visitor)('GET', '/api/v1/catalog/products/tecno-spark-20/offers?zone=bole')).body.offers.find((one) => one.in_stock);
  expect((await caller(visitor)('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 })).status === 200, 'a phone in the cart');
  const guest = await opened('a guest');
  await go(guest, 'en', '/');
  expect((await caller(guest)('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 })).status === 200, 'a phone in the cart of a guest');
  const heavy = [...asked, await weigh(browser, await guest.context().storageState(), '/am/checkout/guest')];
  for (const path of ['/am/account', '/am/checkout', '/am/cart', '/am/selling', '/am/help']) heavy.push(await weigh(browser, reader, path));
  heavy.sort((a, b) => b.all - a.all);
  const over = heavy.filter(({ all, script }) => all > 210 || script > 170);
  expect(over.length === 0, `over the page-weight budget with the rules published:\n  ${over.map(weightOf).join('\n  ')}`);
  console.log(`6 ${heavy.length} pages with all four texts published, each within 210 KB before pictures and 170 KB of script; the heaviest: ${heavy.slice(0, 3).map(weightOf).join('; ')}`);

  // 7. Another version holds from one moment to the next, while the form stands open.
  const newer = async (kind) => {
    const { body: old } = await staff('GET', `/api/v1/admin/rules/${kind}`);
    const more = await staff('PUT', `/api/v1/admin/rules/${kind}`, { body_en: `${old.body_en}\n\nOne line more.`, body_am: `${old.body_am}\n\nአንድ መስመር ተጨምሯል።`, revision: old.revision });
    const done = await staff('POST', `/api/v1/admin/rules/${kind}/publish`, { revision: more.body.revision, holds_from: addis() });
    expect(done.status === 200, `a newer ${kind}: ${JSON.stringify(done.body)}`);
    return done.body.versions[0].version;
  };
  let told = 0;
  for (const lang of ['am', 'en']) {
    const w = words[lang];
    const late = await opened('somebody whose form stands open');
    await go(late, lang, '/register');
    const typed = { name: 'Demo Late', email: `demo-late-${randomInt(1e9)}@example.com`, password: 'demo-only-long-password-2' };
    for (const [field, value] of Object.entries(typed)) await late.fill(`input[name=${field}]`, value);
    told = await newer('buyers');
    const send = main(late).locator('form button[type=submit]');
    await send.tap();
    await main(late).getByRole('alert').filter({ hasText: w.apiErrors.markx_rules_changed }).waitFor();
    for (const [field, value] of Object.entries(typed)) expect((await late.locator(`input[name=${field}]`).inputValue()) === value, `${field} is lost when the rules change (${lang})`);
    await main(late).locator('form a[href$="/rules/buyers"]').waitFor();
    await checked(late, `the rules changed while an account was made (${lang})`);
    await shot(late, 'changed-account', lang);
    await late.setViewportSize(PHONE.viewport);
    await send.tap();
    await late.waitForURL(`${BASE}/${lang}/account`);
    // The same with a shop: a yes is for one version, so the box is empty again.
    await go(late, lang, '/seller');
    const shop = { ...application, legal_name: 'Demo Late PLC', trade_name: 'Demo Late', tin: String(randomInt(1e9, 9e9)), contact_phone: `0918${String(randomInt(1e6)).padStart(6, '0')}` };
    for (const [field, value] of Object.entries(shop)) if (field !== 'kind') await main(late).locator(`[name=${field}]`).fill(value);
    await choosePlace(main(late), lang === 'am' ? 'አዲስ አበባ' : 'Addis Ababa');
    const yes = main(late).locator('input[name=rules]');
    await yes.tap();
    await newer('shops');
    await main(late).getByRole('button', { name: w.seller.applySend }).tap();
    await main(late).getByRole('alert').filter({ hasText: w.apiErrors.markx_rules_changed }).waitFor();
    await late.waitForFunction(() => !document.querySelector('input[name=rules]').checked);
    for (const [field, value] of Object.entries(shop)) if (field !== 'kind') expect((await main(late).locator(`[name=${field}]`).inputValue()) === value, `${field} is lost when the terms for shops change (${lang})`);
    await checked(late, `the terms changed while a shop applied (${lang})`);
    await shot(late, 'changed-shop', lang);
    await late.setViewportSize(PHONE.viewport);
    await main(late).getByRole('button', { name: w.seller.applySend }).tap();
    expect(!/\/seller\/[0-9a-f-]{36}/.test(late.url()), 'the application went out without a yes to the new version');
    await yes.tap();
    await main(late).getByRole('button', { name: w.seller.applySend }).tap();
    await late.waitForURL(/\/seller\/[0-9a-f-]{36}$/);
    await late.close();
  }
  console.log('7 the rules changed while a form stood open: said, the new version is there to read and accept, and everything typed is kept; English and Amharic');

  // 8. A pass of the worker, and everybody has it once. An account is told two minutes after it
  // was made at the earliest, and right after the demo data came they are younger than that.
  const works = () => {
    const done = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api', import.meta.url), encoding: 'utf8' });
    expect(done.status === 0, `the worker: ${done.stderr}`);
  };
  works();
  for (let tries = 0; tries < 4; tries += 1) {
    await go(owner, 'en', '/account?show=messages');
    if (await main(owner).locator('a[href^="/en/rules/buyers"]').count()) break;
    await owner.waitForTimeout(61_000);
    works();
  }
  for (const lang of ['am', 'en']) {
    await go(owner, lang, '/account?show=messages');
    const message = main(owner).locator(`a[href="/${lang}/rules/buyers?version=${told}"]`);
    await message.waitFor();
    expect((await message.count()) === 1, `told ${await message.count()} times (${lang})`);
    await checked(owner, `told of new rules (${lang})`);
    await shot(owner, 'told', lang);
    await owner.setViewportSize(PHONE.viewport);
  }
  await main(owner).locator(`a[href="/en/rules/buyers?version=${told}"]`).tap();
  await owner.getByRole('heading', { level: 1, name: r.names.buyers }).waitFor();
  await go(boss, 'en', '/admin/rules/buyers');
  await main(boss).getByText(r.toldLead).waitFor();
  console.log('8 everybody with an account finds one message about it, which leads to that version');

  nothingElseWentWrong([['a visitor', 422], ...Array.from({ length: 4 }, () => ['somebody whose form stands open', 409]), ...Array.from({ length: refusals }, () => ['the super administrator', 401])]);
  console.log('the rules of MarkX: PASSED');
} finally {
  await browser.close();
}
