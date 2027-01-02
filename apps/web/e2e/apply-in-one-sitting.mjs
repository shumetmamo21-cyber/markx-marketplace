// A shop applies in one sitting, on its owner's phone, and staff check it on a phone in the
// shop (D-156), against a running API (8000) and web app (3000) filled by
// scripts/seed_demo.py (DEMO data; the fake SMS sender):
//
//   MARKX_DEMO_TOTP_SECRET=… node e2e/apply-in-one-sitting.mjs [screenshot-folder]
//   MARKX_BROWSER=chromium|webkit|firefox, MARKX_PHONE=small-and-slow: as main-journeys.mjs
//
// 1. The first form: the page goes in the middle of it, and what was typed is there again;
//    after it was sent, nothing of it is on the phone.
// 2. One page with a box for each paper and for the account. A photo of 50 megapixels, as a
//    phone's camera writes it, is made smaller on the phone, shown, and sent.
// 3. The network breaks: "Try again", and it arrives. A phone that cannot make a photo
//    smaller sends it as it is, and it is taken. A picture with too many pixels is told so.
// 4. A photo is replaced; the day on which the licence ends is written down; the page is
//    closed and opened, and everything is there. The account number is nowhere on the phone.
// 5. The application goes out from the same page, which says what happens next.
// 6. Staff open each paper on the page, without a new tab, beside what the shop wrote:
//    "Right", or "Not right" with the reason. The shop sends that one again, and is approved.
//
// The photos are drawn by the journey itself: no real paper and no real person.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { mkdtempSync, rmSync, statSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { accessible, BASE, caller, connection, expect, fits, main, NOTHING_BETWEEN, nothingElseWentWrong, signIn, signInStaff, until, watch, weigh, weightOf } from './phone.mjs';
import { choosePlace } from './place.mjs';
import { messages } from './name.mjs';

const engines = createRequire(import.meta.url)('playwright');
const ENGINE = process.env.MARKX_BROWSER || 'chromium';
const SLOW = process.env.MARKX_PHONE === 'small-and-slow';
const [shots] = process.argv.slice(2);
const secret = process.env.MARKX_DEMO_TOTP_SECRET;
expect(secret, 'MARKX_DEMO_TOTP_SECRET is not set (the secret that seed_demo.py prints)');
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, messages(lang)]));
const { applying: a, seller: s, labels, admin } = words.en;
const RUN = String(randomInt(1e7, 1e8));
const PATIENCE = SLOW ? 150_000 : 60_000;

/** Made-up papers, drawn with the API's own picture library: "EXAMPLE" and grey lines. */
const folder = mkdtempSync(join(tmpdir(), 'markx-papers-'));
const drawn = spawnSync('uv', ['run', 'python', '-c', `
import sys
from PIL import Image, ImageDraw, ImageFont
Image.MAX_IMAGE_PIXELS = None
def paper(words, size, tone):
    page = Image.new("RGB", size, tone)
    draw = ImageDraw.Draw(page)
    unit = size[0] // 40
    draw.rectangle((unit, unit, size[0] - unit, size[1] - unit), outline="#0b4f3a", width=unit // 6)
    draw.text((2 * unit, 2 * unit), "EXAMPLE, NOT REAL", fill="#0b4f3a", font=ImageFont.load_default(unit * 2.4))
    draw.text((2 * unit, 6 * unit), words, fill="#333333", font=ImageFont.load_default(unit * 2))
    for line in range(10 * unit, size[1] - 3 * unit, unit * 2):
        draw.line((2 * unit, line, size[0] - 2 * unit, line), fill="#b9c4bf", width=unit // 5)
    return page
out = sys.argv[1]
exif = Image.Exif()
exif[0x0112] = 6  # held upright: the camera writes it lying down
# The grain of a real sensor is what makes such a file heavy.
grain = Image.effect_noise((6144, 8160), 26).convert("RGB")
Image.blend(paper("Business licence", (6144, 8160), "#f7f5ee"), grain, 0.18).transpose(Image.Transpose.ROTATE_90).save(out + "/licence.jpg", quality=95, exif=exif)
paper("Identity card", (4032, 3024), "#eef3f7").save(out + "/card.jpg", quality=95)
paper("TIN certificate", (3024, 4032), "#f3f7ee").save(out + "/tin.jpg", quality=95)
paper("The shop", (4032, 3024), "#e4efe9").save(out + "/shop.jpg", quality=92)
Image.new("1", (8160, 6144)).save(out + "/too-many.png")
`, folder], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
expect(drawn.status === 0, `the papers: ${drawn.stderr.slice(-800)}`);
const photo = (name) => join(folder, name);
const WEIGHT = statSync(photo('licence.jpg')).size;
expect(WEIGHT > 12_000_000, `a camera's photo of 50 megapixels weighs more than ${WEIGHT} bytes`);

const DEVICE = SLOW ? { viewport: { width: 320, height: 568 }, hasTouch: true, isMobile: true }
  : ENGINE === 'webkit' ? engines.devices['iPhone 13']
    : ENGINE === 'firefox' ? { viewport: { width: 360, height: 780 }, hasTouch: true }
      : { viewport: { width: 360, height: 780 }, hasTouch: true, isMobile: true };
const browser = await engines[ENGINE].launch();
const opened = async (who, more = {}) => {
  const context = await browser.newContext({ ...NOTHING_BETWEEN, ...DEVICE, ...(shots ? { deviceScaleFactor: 2 } : {}), ...more });
  context.setDefaultTimeout(PATIENCE);
  const page = await context.newPage();
  watch(page, who);
  if (SLOW) {
    // As in main-journeys.mjs (P-136-1), but for the network: a photo of two megabytes
    // would take minutes there, and prove nothing.
    await (await context.newCDPSession(page)).send('Emulation.setCPUThrottlingRate', { rate: 6 });
  }
  return page;
};
const shot = async (page, name, lang) => {
  if (!shots) return;
  await page.addStyleTag({ content: '.bottom-bar { position: static !important; }' });
  for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', DEVICE.viewport]]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(250);
    await page.screenshot({ path: `${shots}/apply-${name}-${device}-${lang}.png`, fullPage: true });
  }
};
const both = async (page, path, name, check) => {
  for (const lang of ['am', 'en']) {
    await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
    await check?.(words[lang], lang);
    await accessible(page, `${name} (${lang})`);
    await fits(page, `${name} (${lang})`);
    await shot(page, name.replace(/\W+/g, '-'), lang);
  }
};

try {
  const PHONE = `0919${RUN.slice(0, 6)}`;
  const owner = await opened('the owner');
  await owner.goto(`${BASE}/en/sign-in?next=/en/seller`);
  await signIn(owner, PHONE);
  await owner.waitForURL(`${BASE}/en/seller`);

  // 1. The first form, and a phone that takes the page away in the middle of it.
  const typed = { legal_name: 'Example Trading PLC', trade_name: `Example Phones ${RUN}`, tin: `00${RUN}`, licence_number: `AA/14/2/${RUN}/2019`, contact_phone: PHONE, shop_address: 'Merkato, example street, shop 9' };
  for (const [field, value] of Object.entries(typed)) await main(owner).locator(`[name=${field}]`).fill(value);
  await choosePlace(main(owner), 'Addis Ababa');
  await owner.goto('about:blank');
  await owner.goto(`${BASE}/en/seller`);
  await main(owner).getByText(a.kept).waitFor();
  for (const [field, value] of Object.entries(typed)) expect((await main(owner).locator(`[name=${field}]`).inputValue()) === value, `${field} is lost with the page`);
  expect((await main(owner).locator('[data-place-chosen]').innerText()).includes('Addis Ababa'), 'the town is lost with the page');
  await main(owner).getByRole('button', { name: s.applySend }).tap();
  await owner.waitForURL(/\/en\/seller\/[0-9a-f-]{36}$/);
  const onThePhone = () => owner.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
  expect(!(await onThePhone()).includes('Example Trading'), 'what was sent is still on the phone');
  const path = new URL(owner.url()).pathname.replace('/en', '');
  const id = path.split('/').at(-1);
  console.log('1 the page went in the middle of the first form, and what was typed was there again; sent, it is gone from the phone');

  // 2. A box for each, and a photo as the camera writes it.
  const box = (name) => main(owner).locator('[data-box]').filter({ has: owner.getByRole('heading', { level: 3, name, exact: true }) });
  const names = ['owner_id', 'business_licence', 'tin_certificate', 'shop_photo'];
  await both(owner, path, 'boxes', async (w) => {
    for (const name of [...names.map((one) => w.labels.docType[one]), w.seller.payoutTitle]) await box(name).waitFor();
  });
  await owner.setViewportSize(DEVICE.viewport);
  const send = main(owner).getByRole('button', { name: s.submit, exact: true });
  expect(await send.isDisabled(), 'an application with nothing in it can be sent');
  // How heavy the last photo was that the page sent: the browsers do not say it of a form.
  await owner.addInitScript(() => {
    const real = window.fetch;
    window.fetch = (input, init) => {
      const file = init?.body instanceof FormData ? init.body.get('file') : null;
      if (file) window.lastPhoto = file.size;
      return real(input, init);
    };
  });
  await owner.reload({ waitUntil: 'networkidle' });
  const sentBytes = () => owner.evaluate(() => window.lastPhoto);
  const choose = (name, file) => box(labels.docType[name]).locator('input[type=file]').setInputFiles(photo(file));
  const isSent = (name) => box(labels.docType[name]).getByText(a.sent, { exact: true }).waitFor();
  const since = Date.now();
  await choose('business_licence', 'licence.jpg');
  await box(labels.docType.business_licence).getByRole('img', { name: a.photoOf.replace('{paper}', labels.docType.business_licence) }).waitFor();
  await isSent('business_licence');
  const took = Date.now() - since;
  const mine = caller(owner);
  const papers = async () => (await mine('GET', `/api/v1${path}/documents`)).body;
  const seen = async (paper) => {
    const { url } = (await mine('POST', `/api/v1${path}/documents/${paper.id}/link`)).body;
    return owner.evaluate(async (address) => {
      const picture = new Image();
      picture.src = address;
      await picture.decode();
      return [picture.naturalWidth, picture.naturalHeight];
    }, url);
  };
  const [licence] = await papers();
  const [width, height] = await seen(licence);
  expect(Math.max(width, height) === 3000 && height > width, `50 megapixels arrived as ${width} x ${height}`);
  const small = await sentBytes();
  expect(small > 100_000 && small < 4_000_000, `the phone sent ${small} bytes`);
  console.log(`2 a photo of 50 megapixels (${Math.round(WEIGHT / 1e6)} MB) was made smaller, shown and sent in ${Math.round(took / 1000)} s: ${width} x ${height}, upright, ${Math.round(small / 1e5) / 10} MB`);

  // 3. The network, a phone that cannot make it smaller, and too many pixels.
  let cut = true;
  connection.drop();
  await owner.route('**/documents', (route) => (cut && route.request().method() === 'POST' ? route.abort('connectionfailed') : route.fallback()));
  const again = box(labels.docType.owner_id).getByRole('button', { name: words.en.errors.tryAgain });
  for (const lang of ['am', 'en']) {
    await owner.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
    const card = box(words[lang].labels.docType.owner_id);
    await card.locator('input[type=file]').setInputFiles(photo('card.jpg'));
    await card.getByRole('button', { name: words[lang].errors.tryAgain }).waitFor();
    await card.getByRole('img').first().waitFor();
    await accessible(owner, `the network broke (${lang})`);
    await shot(owner, 'network', lang);
    await owner.setViewportSize(DEVICE.viewport);
  }
  cut = false;
  connection.back();
  await again.tap();
  await isSent('owner_id');
  await choose('tin_certificate', 'too-many.png');
  await box(labels.docType.tin_certificate).getByText(words.en.apiErrors.image_too_many_pixels).waitFor();
  // A phone whose browser cannot draw it: the file goes as the camera wrote it.
  await owner.evaluate(() => {
    HTMLCanvasElement.prototype.getContext = () => null;
  });
  await choose('tin_certificate', 'licence.jpg');
  await isSent('tin_certificate');
  expect(await sentBytes() === WEIGHT, `not the photo as it was: ${await sentBytes()} bytes`);
  const whole = (await papers()).find((one) => one.doc_type === 'tin_certificate');
  expect(same(await seen(whole), [2259, 3000]), `the photo as the camera wrote it arrived as ${await seen(whole)}`);
  console.log('3 the network broke and "Try again" sent it; a phone that cannot make it smaller sends all 50 megapixels, and they are taken; too many pixels are called that');

  // 4. Replaced, the day, and a page that is closed and opened.
  await owner.reload({ waitUntil: 'networkidle' });
  await choose('tin_certificate', 'tin.jpg');
  await isSent('tin_certificate');
  expect((await papers()).filter((one) => one.doc_type === 'tin_certificate').length === 1, 'the photo that was replaced is still shown');
  await choose('shop_photo', 'shop.jpg');
  await isSent('shop_photo');
  const day = new Date(Date.now() + 200 * 86_400_000).toISOString().slice(0, 10);
  expect(await main(owner).locator('input[type=date]').count() === 2, 'a day is asked for a paper that has none, or not for one that has');
  await box(labels.docType.business_licence).locator('input[type=date]').fill(day);
  await box(labels.docType.business_licence).getByText(a.endKept).waitFor();
  // A better photo of the same paper: the day stays beside it.
  const [before] = (await papers()).filter((one) => one.doc_type === 'business_licence');
  await choose('business_licence', 'licence.jpg');
  await isSent('business_licence');
  const [better] = (await papers()).filter((one) => one.doc_type === 'business_licence');
  expect(better.id !== before.id && better.expires_on === day, `the day is lost with the photo: ${JSON.stringify(better)}`);
  const NUMBER = `1000${RUN}55`;
  const account = box(s.payoutTitle);
  await account.locator('input[name=provider_name]').fill('Example Bank');
  await account.locator('input[name=account_name]').fill('Example Trading PLC');
  await account.locator('input[name=account_number]').fill(NUMBER);
  const kept = await onThePhone();
  expect(kept.includes('Example Bank') && !kept.includes(NUMBER) && !kept.includes(RUN + '55'), `what the phone keeps: ${kept}`);
  await owner.goto('about:blank');
  await owner.goto(`${BASE}/en${path}`, { waitUntil: 'networkidle' });
  expect(await main(owner).locator('[data-box=sent]').count() === 4, 'the four papers are not there again');
  expect(await box(labels.docType.business_licence).locator('input[type=date]').inputValue() === day, 'the day is lost with the page');
  // The phone puts it back once the page has started, which on a slow one is a moment after it stands there.
  await until(owner, () => document.querySelector('main input[name=provider_name]')?.value === 'Example Bank', undefined, 'the account is lost with the page');
  expect(await account.locator('input[name=account_name]').inputValue() === 'Example Trading PLC' && await account.locator('input[name=account_number]').inputValue() === '', 'the account after the page went');
  await box(labels.docType.shop_photo).getByRole('button', { name: a.show }).tap();
  await box(labels.docType.shop_photo).getByRole('img').waitFor();
  await account.locator('input[name=account_number]').fill(NUMBER);
  await account.getByRole('button', { name: s.payoutSave }).tap();
  await account.getByText(s.payoutEnding.replace('{last4}', NUMBER.slice(-4)), { exact: false }).waitFor();
  expect(!(await onThePhone()).includes('Example Bank'), 'the account that was sent is still on the phone');
  console.log('4 a photo replaced, the day written down, the page closed and opened: all of it is there; the account number was never kept on the phone');

  // 5. Out it goes.
  await both(owner, path, 'everything is there', () => main(owner).locator('[data-box=sent]').nth(4).waitFor());
  await owner.setViewportSize(DEVICE.viewport);
  if (ENGINE === 'chromium') {
    const heavy = await weigh(browser, await owner.context().storageState(), `/am${path}`);
    expect(heavy.all <= 210 && heavy.script <= 170, `over the page-weight budget: ${weightOf(heavy)}`);
    console.log(`  ${weightOf(heavy)}`);
  }
  await send.tap();
  await main(owner).getByRole('heading', { name: a.nextTitle }).waitFor();
  expect(await main(owner).locator('[data-box]').count() === 0, 'a photo can still be replaced after the application went out');
  await both(owner, path, 'what happens next', (w) => main(owner).getByRole('heading', { name: w.applying.nextTitle }).waitFor());
  console.log('5 sent from the same page, which says what happens next');

  // 6. Staff, on a phone, in the shop.
  const staff = await opened('staff');
  const refusals = await signInStaff(staff, secret);
  const tabs = [];
  staff.context().on('page', (tab) => tabs.push(tab.url()));
  const card = (type) => main(staff).locator(`[data-paper=${type}]`);
  const open = async (type, w = words.en) => {
    await card(type).getByRole('button', { name: w.admin.paperOpen }).tap();
    await card(type).getByRole('img').waitFor();
    await staff.waitForFunction((name) => document.querySelector(`[data-paper=${name}] img`)?.naturalWidth > 0, type);
  };
  for (const lang of ['am', 'en']) {
    await staff.goto(`${BASE}/${lang}/admin/sellers/${id}`, { waitUntil: 'networkidle' });
    await open('business_licence', words[lang]);
    await accessible(staff, `a paper, opened by staff (${lang})`);
    await shot(staff, 'staff', lang);
    await staff.setViewportSize(DEVICE.viewport);
  }
  for (const fact of ['Example Trading PLC', typed.trade_name, typed.tin, typed.licence_number]) await card('business_licence').getByText(fact, { exact: true }).waitFor();
  await card('business_licence').getByRole('button', { name: a.larger }).tap();
  await accessible(staff, 'a paper, made larger (en)');
  await card('business_licence').getByRole('button', { name: a.smaller }).tap();
  await card('business_licence').getByRole('button', { name: admin.paperWrong }).tap();
  await card('business_licence').getByLabel(admin.paperWhy).fill('The number cannot be read');
  await card('business_licence').getByRole('button', { name: admin.paperWrongSend }).tap();
  await card('business_licence').getByText(labels.documentStatus.rejected, { exact: true }).waitFor();
  // Whoever goes by keyboard or by ear still stands on that paper.
  await staff.waitForFunction(() => document.activeElement?.closest('[data-paper=business_licence]'));
  for (const type of ['owner_id', 'tin_certificate', 'shop_photo']) {
    await open(type);
    await card(type).getByRole('button', { name: new RegExp(`^${admin.paperRight}\\b`) }).tap();
    await card(type).getByText(labels.documentStatus.accepted, { exact: true }).waitFor();
  }
  expect(tabs.length === 0, `a new tab opened: ${tabs}`);
  await both(staff, `/admin/sellers/${id}`, 'staff looked at it', (w) => main(staff).getByText(w.admin.papersAllSeen).waitFor());
  await staff.setViewportSize(DEVICE.viewport);
  const ask = main(staff).getByLabel(admin.requestReason);
  expect(await ask.inputValue() === `${labels.docType.business_licence}: The number cannot be read`, `what is asked for: ${await ask.inputValue()}`);
  await main(staff).getByRole('button', { name: admin.requestDocuments, exact: true }).tap();
  await main(staff).getByText(labels.reviewState.needs_documents, { exact: false }).first().waitFor();
  // The shop reads what is not right and sends that one again.
  await both(owner, path, 'not right yet', (w) => box(w.labels.docType.business_licence).getByText('The number cannot be read', { exact: false }).waitFor());
  await owner.setViewportSize(DEVICE.viewport);
  expect(same(await main(owner).locator('input[type=file]').evaluateAll((all) => all.map((one) => one.name)), ['business_licence', 'other']), 'a photo of a paper that is right can be replaced, or no other paper can be sent');
  await choose('business_licence', 'licence.jpg');
  await isSent('business_licence');
  await send.tap();
  await main(owner).getByRole('heading', { name: a.nextTitle }).waitFor();
  await staff.reload({ waitUntil: 'networkidle' });
  await open('business_licence');
  await card('business_licence').getByRole('button', { name: new RegExp(`^${admin.paperRight}\\b`) }).tap();
  await card('business_licence').getByText(labels.documentStatus.accepted, { exact: true }).waitFor();
  await main(staff).getByLabel(admin.seenVisit).check();
  await main(staff).getByLabel(admin.payoutMatches).check();
  await main(staff).getByRole('button', { name: admin.approve, exact: true }).tap();
  await main(staff).getByText(labels.sellerStatus.active, { exact: false }).first().waitFor();
  expect((await mine('GET', `/api/v1${path}`)).body.status === 'active', 'the shop is not open');
  console.log('6 staff opened each paper on the page beside what the shop wrote, said what was not right and why, and approved the shop once it came again');

  nothingElseWentWrong([['the owner', 422], ...Array.from({ length: refusals }, () => ['staff', 401])]);
  console.log('a shop applies in one sitting: PASSED');
} finally {
  await browser.close();
  rmSync(folder, { recursive: true, force: true });
}
function same(one, other) {
  return JSON.stringify(one) === JSON.stringify(other);
}
