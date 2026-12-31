// Seven small repairs (D-128), the six of them that need no email; the
// seventh, an address that is corrected, is correct-email.mjs. In a real
// browser, on a small phone, against a running API (8000) and web app (3000)
// filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/small-repairs.mjs [screenshot-dir]
//
// The secret is the demo staff authenticator secret seed_demo.py printed.
//
// 1. The bar at the bottom, of the shop's pages and of the seller centre: on
//    phones 320 and 360 pixels wide, in letters as wide as they come and a
//    third larger, every word stands on one line, in both languages; with
//    letters twice as large no word lies over the next.
// 2. A new application: "Send my application" cannot be pressed while something
//    is missing, and says what, before anybody presses it; once nothing is
//    missing it is sent.
// 3. A guest orders and loads the page again: the link to the order is still
//    there. Another tab of the same phone does not have it. The guest takes it
//    away, and it is gone. Another guest's answer is lost with the connection,
//    and they load the page again: they find their order all the same, until
//    somebody has signed in and out in that tab.
// 4. A problem with an order. The buyer's message and photo, and the shop's
//    answer, whose answers were lost, are sent again and are there once.
//    MarkX then decides while the shop's page is open: what the shop sends
//    after that is not added, and the page is read again and shows the
//    decision; so is the buyer's.
// 5. A shop suggests a product; the answer is lost, and it is sent again:
//    MarkX has it once.
// 6. Found on the way: what the search box suggested for other words is gone
//    as soon as they are, and not only when the next suggestions arrive.
//
// It leaves one decided problem, two guest orders (cancelled again), one
// application and one suggested product in the demo data.
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, connection, expect, fits, letters, main, menu, nothingElseWentWrong, PHONE, readOut, same, SHOPS, signIn, until, watch } from './phone.mjs';
import { unusedCode } from './staff-code.mjs';
import { choosePlace } from './place.mjs';
import { BRAND } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const SECRET = process.env.MARKX_DEMO_TOTP_SECRET;
if (!SECRET) throw new Error('set MARKX_DEMO_TOTP_SECRET to the demo staff authenticator secret');
const RUN = `${randomInt(100000, 1000000)}`;
const SMALL = { ...PHONE, viewport: { width: 320, height: 640 } };
const button = (part, name) => part.getByRole('button', { name, exact: true });
const shot = (page, name) => (shots ? page.screenshot({ path: `${shots}/small-repairs-${name}.png`, fullPage: true }) : null);
/** What the API must have done, and its answer. */
const done = async (answer, what) => {
  const { status, body } = await answer;
  expect(status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
  return body;
};
/** The next call to `path` reaches MarkX, and its answer is lost on the way. */
const loseAnswer = (page, path) => page.route(path, async (route) => {
  connection.drop();
  const answer = await route.fetch();
  // Whoever reads the log of a run that failed sees what the page could not.
  if (!answer.ok()) console.log(`  (the answer that is lost here was a refusal: ${answer.status()} ${await answer.text()})`);
  await route.abort('connectionfailed');
}, { times: 1 });
// A small photo, made here.
const PHOTO = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAHgAAABaCAIAAAD8YgW4AAAA4UlEQVR4nO3QQRHAIADAMEDIdCIRWVOx8liioNf57DP43rod8BdGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjRkeMjhgdMTpidMToiNERoyNGR4yOGB0xOmJ0xOiI0RGjI0ZHjI4YHTE6YnTE6IjREaMjL6p6AhINcwbMAAAAAElFTkSuQmCC', 'base64');
const photo = (name) => ({ name, mimeType: 'image/png', buffer: PHOTO });

/** How each word of the bar at the bottom stands: on how many lines, and
 * whether it lies over its neighbour's place or is cut. */
const words = (page) => page.locator('.bottom-bar li').evaluateAll((items) => items.map((item) => {
  const walk = document.createTreeWalker(item, NodeFilter.SHOW_TEXT);
  let text = null;
  while (walk.nextNode()) if (walk.currentNode.data.trim()) text = walk.currentNode;
  const range = document.createRange();
  range.selectNodeContents(text);
  const own = item.getBoundingClientRect();
  const word = range.getBoundingClientRect();
  return { word: text.data.trim(), lines: new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size, over: word.left < own.left - 1 || word.right > own.right + 1, wide: word.width };
}));
/** A device's own letters may be wider than those of this computer: they are
 * spread here until the longest word is as wide as the widest font makes it
 * ("Categories" in DejaVu Sans, 73 pixels at 12). */
async function widestLetters(page) {
  const longest = (await words(page)).reduce((a, b) => (b.wide > a.wide ? b : a));
  const missing = (73 - longest.wide) / longest.word.length;
  if (longest.word === 'Categories' && missing > 0) await page.addStyleTag({ content: `.bottom-bar a { letter-spacing: ${missing.toFixed(2)}px; }` });
}

const browser = await chromium.launch();
try {
  // 1. The bar at the bottom.
  const shopContext = await browser.newContext(PHONE);
  const shop = await shopContext.newPage();
  watch(shop, 'shop');
  await shop.goto(`${BASE}/en/sign-in?next=/en/account?show=menu`);
  await signIn(shop, SHOPS['merkato-mobile']);
  await shop.waitForURL(menu);
  const shopCalls = caller(shop);
  const { seller_id: sellerId } = (await done(shopCalls('GET', '/api/v1/me'), 'the shop')).sellers[0];
  let measured = 0;
  for (const width of [320, 360]) {
    for (const [page_, path] of [['the shop front', ''], ['the seller centre', `/seller/${sellerId}`]]) {
      for (const lang of ['en', 'am']) {
        const context = await browser.newContext({ ...PHONE, viewport: { width, height: 700 }, storageState: path ? await shopContext.storageState() : undefined });
        const page = await context.newPage();
        watch(page, 'bar');
        await page.goto(`${BASE}/${lang}${path}`);
        await page.locator('.bottom-bar').waitFor();
        await widestLetters(page);
        // The usual letters (16 pixels), and a third larger where the five words together have room then.
        for (const size of !path && width === 360 ? [16, 21] : [16]) {
          await (await context.newCDPSession(page)).send('Page.setFontSizes', { fontSizes: { standard: size, fixed: size - 3 } });
          const broken = (await words(page)).filter(({ lines, over }) => lines > 1 || over);
          expect(broken.length === 0, `${page_} (${lang}), ${width} pixels, letters of ${size}: ${JSON.stringify(broken)}`);
          measured += 1;
        }
        if (width === 320 && lang === 'en') await shot(page, path ? 'bar-seller-centre' : 'bar');
        await letters(page, 2);
        const over = (await words(page)).filter((word) => word.over);
        expect(over.length === 0, `${page_} (${lang}), ${width} pixels, letters twice as large, one word over the next: ${JSON.stringify(over)}`);
        await fits(page, `${page_} (${lang}) with letters twice as large`);
        await context.close();
      }
    }
  }
  console.log(`1 the bar at the bottom, measured ${measured} times: every word on one line, on phones 320 and 360 pixels wide, in letters as wide as they come; none over the next when they are twice as large`);

  // 2. An application says what is missing.
  const newContext = await browser.newContext(PHONE);
  const applicant = await newContext.newPage();
  watch(applicant, 'applicant');
  const NEW = `0917${RUN}`;
  await applicant.goto(`${BASE}/en/sign-in?next=/en/account?show=menu`);
  await signIn(applicant, NEW);
  await applicant.waitForURL(menu);
  const asApplicant = caller(applicant);
  const applied = await done(asApplicant('POST', '/api/v1/seller/applications', {
    kind: 'business', legal_name: 'Demo Repairs PLC', trade_name: `Demo Repairs ${RUN}`, tin: `77${RUN}88`, licence_number: `AA/14/2/${RUN}/2019`,
    contact_phone: NEW, shop_address: 'Merkato, demo street (demo)',
  }), 'an application');
  const overview = (lang) => `${BASE}/${lang}/seller/${applied.id}`;
  await applicant.goto(overview('en'), { waitUntil: 'networkidle' });
  const send = main(applicant).getByRole('button', { name: 'Send my application for review' });
  await send.waitFor();
  expect(await send.isDisabled(), '"Send my application" can be pressed while something is missing');
  const why = "You can send it once nothing is missing. Still missing: Owner's ID, Business licence, TIN certificate, Photo of the shop, Payout account.";
  await main(applicant).getByText(why, { exact: true }).waitFor();
  expect(await send.evaluate((b) => document.getElementById(b.getAttribute('aria-describedby') ?? '')?.textContent) === why, 'the button does not say why it is off to whoever goes by ear');
  await accessible(applicant, 'an application with something missing (en)');
  await fits(applicant, 'an application with something missing (en)');
  await shot(applicant, 'application-missing-en');
  await applicant.goto(overview('am'));
  await main(applicant).getByText('አሁንም የሚጎድለው፦ የባለቤቱ መታወቂያ፣', { exact: false }).waitFor();
  await accessible(applicant, 'an application with something missing (am)');
  await fits(applicant, 'an application with something missing (am)');
  await shot(applicant, 'application-missing-am');
  const upload = (type) => applicant.evaluate(async ([path, docType, bytes]) => {
    const csrf = decodeURIComponent(document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')).split('=')[1]);
    const form = new FormData();
    form.set('doc_type', docType);
    form.set('file', new Blob([Uint8Array.from(atob(bytes), (c) => c.charCodeAt(0))], { type: 'image/png' }), 'demo.png');
    return (await fetch(path, { method: 'POST', headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf }, body: form })).status;
  }, [`/api/v1/seller/${applied.id}/documents`, type, PHOTO.toString('base64')]);
  for (const type of ['owner_id', 'business_licence', 'tin_certificate']) expect((await upload(type)) === 201, `upload ${type}`);
  await done(asApplicant('PUT', `/api/v1/seller/${applied.id}/payout-account`, { kind: 'bank', provider_name: 'Demo Bank', account_name: 'Demo Repairs PLC', account_number: `5000${RUN}` }), 'a payout account');
  await applicant.goto(overview('en'));
  await main(applicant).getByText('Still missing: Photo of the shop.', { exact: false }).waitFor();
  expect((await upload('shop_photo')) === 201, 'upload shop_photo');
  await applicant.reload({ waitUntil: 'networkidle' });
  expect(await main(applicant).locator('[data-still-missing]').count() === 0 && !(await send.isDisabled()), 'nothing is missing, and it still cannot be sent');
  await send.tap();
  await main(applicant).getByText('Application: Waiting for review', { exact: false }).waitFor();
  await newContext.close();
  console.log('2 "Send my application" says what is missing before anybody presses it, in both languages, and is sent once nothing is');

  // 3. A guest finds the order again.
  const guestContext = await browser.newContext(SMALL);
  const guest = await guestContext.newPage();
  watch(guest, 'guest');
  await guest.goto(`${BASE}/en`);
  const asGuest = caller(guest);
  // As in guest-checkout.mjs: a phone that a shop's own rider brings to Bole.
  const offer = (await done(asGuest('GET', '/api/v1/catalog/products/tecno-spark-20/offers?zone=bole'), 'offers')).offers.find((one) => one.delivery_method === 'seller_rider' && one.in_stock);
  expect(offer, 'no shop brings a Tecno Spark 20 to Bole');
  const order = async (page, name) => {
    await done(caller(page)('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 }), 'the cart');
    await page.goto(`${BASE}/en/checkout/guest`, { waitUntil: 'networkidle' });
    await page.fill('input[name=recipient]', name);
    await page.fill('input[name=phone]', `0918${randomInt(100000, 1000000)}`);
    await choosePlace(page, 'Bole Medhanialem');
    await page.fill('input[name=landmark]', 'Demo: the green gate');
    await button(main(page), 'Review').tap();
    return main(page).getByRole('button', { name: 'Place order' }); // with the sum in it
  };
  await (await order(guest, 'Demo Guest')).tap();
  const link = main(guest).locator('[data-guest-link]');
  await link.waitFor();
  const first = (await link.innerText()).trim();
  const placed = await main(guest).getByRole('heading', { level: 1 }).innerText();
  await main(guest).getByText('For 30 minutes after your order the link stays here, in this tab only', { exact: false }).waitFor();
  await accessible(guest, 'a guest has ordered (en)');
  await fits(guest, 'a guest has ordered (en)');
  await guest.reload();
  await link.waitFor();
  expect((await main(guest).getByRole('heading', { level: 1 }).innerText()) === placed, 'after loading the page again another order is shown');
  const again = (await link.innerText()).trim();
  expect(new URL(again).pathname === new URL(first).pathname, `the link found again leads elsewhere: ${again}`);
  await accessible(guest, "a guest's order, the page loaded again (en)");
  await shot(guest, 'guest-again-en');
  await guest.goto(`${BASE}/am/checkout/guest`);
  await link.waitFor();
  await main(guest).getByText('በዚህ ትር (tab) ውስጥ ብቻ', { exact: false }).waitFor();
  await accessible(guest, "a guest's order, the page loaded again (am)");
  await fits(guest, "a guest's order, the page loaded again (am)");
  await shot(guest, 'guest-again-am');
  // The next person on the same phone opens a tab of their own.
  const nextTab = await guestContext.newPage();
  watch(nextTab, 'next');
  await nextTab.goto(`${BASE}/en/checkout/guest`);
  await main(nextTab).getByText('Your cart is empty', { exact: false }).first().waitFor();
  expect(await nextTab.locator('[data-guest-link]').count() === 0, "another tab shows the guest's order");
  await nextTab.close();
  // What the browser keeps opens nothing by itself, and says nothing of anybody.
  const kept = await guest.evaluate(() => JSON.stringify([{ ...sessionStorage }, { ...localStorage }]));
  expect(!/Demo Guest|0918|green gate|track\/|signature/.test(kept), `the browser keeps something of the guest's: ${kept}`);
  await button(main(guest), 'ከዚህ ገጽ አስወግድ').tap();
  await readOut(guest, 'ይህ ገጽ ሊንኩን ከእንግዲህ አያሳይም።', 'after the link was taken away');
  await guest.reload();
  await main(guest).getByText('ቅርጫትዎ ባዶ ነው።').first().waitFor();
  expect(await link.count() === 0, 'the link is shown again after it was taken away');
  // Cancelled again, as the guest may: the goods go back on sale, and the next
  // guest is not one too many from this address (three may wait at once).
  const cancel = async (page, one) => {
    await page.goto(one);
    await button(main(page), 'Cancel this part').tap();
    await button(main(page), 'Yes, cancel it').tap();
    await main(page).getByText('Cancelled', { exact: false }).first().waitFor();
  };
  await cancel(guest, first);
  // Another guest: the order arrives, its answer does not, and they load the page again.
  const lostContext = await browser.newContext(PHONE);
  const lost = await lostContext.newPage();
  watch(lost, 'lost');
  await lost.goto(`${BASE}/en`);
  const place = await order(lost, 'Demo Guest Two');
  await loseAnswer(lost, '**/api/v1/checkout/guest?*');
  await place.tap();
  await button(main(lost), 'Try again').waitFor();
  connection.back();
  await lost.reload();
  const found = main(lost).locator('[data-guest-link]');
  await found.waitFor();
  const second = (await found.innerText()).trim();
  // Somebody else signs in and out again in that very tab: the guest's order is not theirs to see.
  await lost.goto(`${BASE}/en/sign-in?next=/en/account?show=menu`);
  await signIn(lost, `0918${randomInt(100000, 1000000)}`);
  await lost.waitForURL(menu);
  await main(lost).getByRole('button', { name: 'Sign out', exact: true }).tap();
  await lost.waitForURL(`${BASE}/en`);
  await lost.goto(`${BASE}/en/checkout/guest`);
  await main(lost).getByText('Your cart is empty', { exact: false }).first().waitFor();
  expect(await found.count() === 0, "after somebody signed in and out the guest's order is shown again");
  await cancel(lost, second);
  await guestContext.close();
  await lostContext.close();
  console.log(`3 a guest who loads the page again finds the link to their order, in the same tab and nowhere else, until they take it away or somebody signs out there; so does one whose answer was lost`);

  // 4. A problem, whose messages are lost on the way, and a decision in between.
  const buyerContext = await browser.newContext(PHONE);
  const buyer = await buyerContext.newPage();
  watch(buyer, 'buyer');
  await buyer.goto(`${BASE}/en/sign-in?next=/en/account?show=menu`);
  await signIn(buyer, `0919${RUN}`);
  await buyer.waitForURL(menu);
  const asBuyer = caller(buyer);
  const area = (await done(asBuyer('GET', '/api/v1/delivery/zones'), 'the areas')).flatMap((zone) => zone.areas).find((one) => one.is_active);
  const address = await done(asBuyer('POST', '/api/v1/me/addresses', { recipient_name: 'Demo Buyer', phone: `0919${RUN}`, delivery_area_id: area.id, landmark: 'Demo: next to the school' }), 'an address');
  const wanted = (await done(shopCalls('GET', `/api/v1/seller/${sellerId}/offers?lang=en`), "the shop's offers")).find((o) => o.status === 'active' && o.on_hand - o.reserved > 0 && o.price_santim < 2_000_000);
  await done(asBuyer('PUT', `/api/v1/cart/items/${wanted.id}`, { quantity: 1 }), 'the cart');
  const deliveries = [{ store_slug: 'merkato-mobile', method: 'shop_collection' }];
  const quote = await done(asBuyer('POST', '/api/v1/checkout/quote', { address_id: address.id, deliveries }), 'the price');
  const bought = await done(asBuyer('POST', '/api/v1/checkout', { address_id: address.id, deliveries, payment_method: 'cash', expected_total_santim: quote.grand_total_santim, idempotency_key: `repairs-journey-${Date.now()}` }), 'the order');
  const part = bought.seller_orders[0].id;
  const theirs = `/api/v1/seller/${sellerId}/orders/${part}`;
  for (const step of ['confirm', 'ready']) await done(shopCalls('POST', `${theirs}/${step}`, {}), step);
  const { seller_orders: [{ handover_code: code }] } = await done(asBuyer('GET', `/api/v1/me/orders/${bought.id}`), 'the code');
  await done(shopCalls('POST', `${theirs}/handover`, { code }), 'the goods');
  await done(asBuyer('POST', `/api/v1/me/orders/${bought.id}/seller-orders/${part}/problem`, { problem_type: 'damaged', description: 'Demo: the box was open.' }), 'the problem');
  const problem = async () => (await done(asBuyer('GET', `/api/v1/me/orders/${bought.id}?lang=en`), 'the problem')).seller_orders[0].problem;

  /** Sends what is in the form; the answer is lost; sends it again. */
  const twice = async (page, path, press) => {
    await loseAnswer(page, path);
    await press();
    const retry = button(main(page), 'Try again');
    await retry.waitFor();
    connection.back();
    await retry.tap();
  };
  await buyer.goto(`${BASE}/en/orders/${bought.id}`, { waitUntil: 'networkidle' });
  await main(buyer).getByLabel('Add a message').fill('Demo: the seal was broken.');
  await twice(buyer, '**/problem/messages', () => button(main(buyer), 'Send message').tap());
  await readOut(buyer, 'Message sent.', 'after a message whose first answer was lost');
  await main(buyer).locator('input[type=file]').setInputFiles(photo('box.png'));
  await twice(buyer, '**/problem/photos', () => button(main(buyer), 'Upload photo').tap());
  await main(buyer).getByText('Photo added.', { exact: true }).waitFor();
  await shop.goto(`${BASE}/en/seller/${sellerId}/orders/${part}`, { waitUntil: 'networkidle' });
  await main(shop).getByLabel('Write to the buyer').fill('Demo: we bring another one.');
  await twice(shop, '**/problem/reply', () => main(shop).locator('form', { has: shop.locator('textarea[name=body]') }).locator('button[type=submit]:not([data-retry])').tap());
  await until(shop, () => document.querySelector('main textarea[name=body]')?.value === '', null, 'the answer that was sent again is still in the form');
  const said = (await problem()).messages.map(({ author_type: who, body }) => `${who}: ${body}`);
  expect(same(said, ['buyer: Demo: the seal was broken.', 'seller: Demo: we bring another one.']), `the messages: ${JSON.stringify(said)}`);
  const pictures = await done(asBuyer('GET', `/api/v1/me/orders/${bought.id}/seller-orders/${part}/problem/photos`), 'the photos');
  expect(pictures.length === 1, `the photo is there ${pictures.length} times`);

  // MarkX decides while both pages are open.
  const staffContext = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const staff = await staffContext.newPage();
  watch(staff, 'staff');
  await staff.goto(`${BASE}/en/admin/sign-in`);
  await staff.fill('input[name=phone]', '0911000900');
  await staff.fill('input[name=password]', process.env.MARKX_DEMO_STAFF_PASSWORD || 'demo-only-staff-password-1');
  let refusals = 0;
  // A code already taken in this half minute is refused once (replay protection).
  for (;;) {
    await staff.fill('input[name=totp]', await unusedCode(SECRET));
    await staff.getByRole('button', { name: 'Sign in', exact: true }).click();
    if ((await Promise.race([staff.waitForURL(/\/en\/admin(?!\/sign-in)/).then(() => 'in'), staff.locator('form [role=alert]').waitFor().then(() => 'refused')])) === 'in') break;
    refusals += 1;
    expect(refusals < 3, 'the administrator cannot sign in');
    await staff.waitForTimeout(30_000 - (Date.now() % 30_000) + 1_000);
  }
  const asStaff = caller(staff);
  await buyer.goto(`${BASE}/en/orders/${bought.id}`, { waitUntil: 'networkidle' });
  await done(asStaff('POST', `/api/v1/admin/orders/seller-orders/${part}/resolve-problem`, { decision: 'seller_refunded', reason: 'Demo: the box had been opened.', goods_returned: true }), 'the decision');
  const decided = 'This problem has ended already, so what you sent was not added. How it ended stands here.';
  await main(shop).locator('textarea[name=body]').fill('Demo: one more thing.');
  await main(shop).locator('form', { has: shop.locator('textarea[name=body]') }).locator('button[type=submit]').tap();
  await readOut(shop, decided, 'after the shop answered a problem that was decided');
  await main(shop).getByText('How it ended: all the money back', { exact: false }).waitFor();
  expect(await main(shop).locator('textarea[name=body], input[type=file]').count() === 0, 'a decided problem still takes answers');
  await accessible(shop, 'a problem decided while the page was open, for the shop (en)');
  await fits(shop, 'a problem decided while the page was open, for the shop (en)');
  await shot(shop, 'decided-shop-en');
  // The goods came back, and the shop says that they are good (D-176): they are on sale again.
  for (const one of await main(shop).locator('[data-goods-back]').getByRole('checkbox').all()) await one.check();
  await button(main(shop), 'Put these on sale again').tap();
  await main(shop).getByText('Your stock is right again.').waitFor();
  await main(buyer).locator('input[type=file]').setInputFiles(photo('late.png'));
  await button(main(buyer), 'Upload photo').tap();
  await readOut(buyer, decided, 'after the buyer sent a photo of a problem that was decided');
  await main(buyer).getByText('How it ended:', { exact: false }).waitFor();
  await accessible(buyer, 'a problem decided while the page was open, for the buyer (en)');
  await shot(buyer, 'decided-buyer-en');
  expect((await problem()).messages.length === 2, 'something was added after the decision');
  await buyerContext.close();
  console.log('4 a message, a photo and an answer, sent again after a lost connection, are there once; after the decision nothing is added, and both pages are read again and show it');

  // 5. A suggested product.
  await shop.goto(`${BASE}/en/seller/${sellerId}/offers/propose?category=phones`, { waitUntil: 'networkidle' });
  const form = main(shop).locator('form', { has: shop.locator('input[name=name_en]') });
  await form.locator('input[name=name_am]').fill(`የሙከራ ስልክ ${RUN}`);
  await form.locator('input[name=name_en]').fill(`Demo phone ${RUN}`);
  // Whatever else the category asks for: the first choice, or a number.
  for (const field of await form.locator('select:visible').all()) if (!(await field.inputValue()) && (await field.locator('option').count()) > 1) await field.selectOption({ index: 1 });
  for (const field of await form.locator('input[type=number]:visible').all()) if (!(await field.inputValue())) await field.fill('6');
  await form.locator('input[type=file]').setInputFiles(photo('phone.png'));
  await twice(shop, '**/product-proposals', () => form.locator('button[type=submit]:not([data-retry])').tap());
  await until(shop, () => document.querySelector('main input[name=name_en]')?.value === '', null, 'the suggestion that was sent again is still in the form');
  await accessible(shop, 'a product was suggested (en)');
  const suggested = (await done(asStaff('GET', '/api/v1/admin/catalog/products?status=pending_review&limit=200'), `what waits for ${BRAND}`)).filter((one) => JSON.stringify(one).includes(`Demo phone ${RUN}`));
  expect(suggested.length === 1, `the suggested product is there ${suggested.length} times`);
  console.log(`5 a suggested product, sent again after a lost connection, waits for ${BRAND} once`);

  // 6. Suggestions for other words.
  const search = await (await browser.newContext(PHONE)).newPage();
  watch(search, 'search');
  await search.goto(`${BASE}/en`, { waitUntil: 'networkidle' });
  const box = search.locator('header input[type=search]');
  const suggestions = search.locator('#q-suggestions a');
  await box.fill('tecno spark');
  await suggestions.first().waitFor();
  let answer;
  const held = new Promise((go) => { answer = go; });
  await search.route((url) => url.pathname.endsWith('/search/suggest') && url.searchParams.get('q') === 'te', async (route) => { await held; await route.continue(); });
  const asked = search.waitForRequest((request) => new URL(request.url()).searchParams.get('q') === 'te');
  await box.fill('t');
  await box.fill('te');
  await asked;
  expect(await suggestions.count() === 0, 'suggestions for "tecno spark" stand under "te"');
  answer();
  await suggestions.first().waitFor();
  console.log('6 what was suggested for other words is gone before the next suggestions arrive');

  nothingElseWentWrong([['shop', 409], ['buyer', 409], ...Array.from({ length: refusals }, () => ['staff', 401])]);
  console.log('the small repairs: all steps passed');
} finally {
  await browser.close();
}
