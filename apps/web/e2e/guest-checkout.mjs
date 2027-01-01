// Guest checkout (C-07, D-108) in a real browser, against a running API
// (port 8000) and web app (port 3000) filled by scripts/seed_demo.py (DEMO
// data).
//
//   node e2e/guest-checkout.mjs [screenshot-folder]
//
// A visitor without Telegram orders as a guest, on a 360 px phone: from the
// sign-in page's "Order as a guest", with a name, an address and a phone
// number (a new one each run). Delivered to the door, paid at the door; the
// guest gets the tracking link (keeping it: keep-order.mjs, D-167), and the page shows nothing
// of the demo buyer's account. Until the shop answers, the link offers one
// action: cancelling (F-28, D-109). The shop accepts, packs and sends the
// parcel; the cancel is gone, and the guest's link shows the handover code,
// which the shop enters at the door. Then the same pages in Amharic, and a
// second guest order cancelled from its link before the shop answers: the
// page asks once more, and the shop's stock is back at once. That a guest
// using an existing account's number sees nothing of it is proven by the
// API's tests (tests/api/test_d108_guest_checkout.py).
//
// It leaves one guest order delivered, which stays open until its problem
// window ends: one address may hold three open guest orders (P-108-4), so
// on one database about three runs fit in three days, and each run's
// cancellation counts towards the address's cool-down (three in a day,
// P-109-1). Guest orders never count against an account, so no other
// journey's buyer is affected.
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';

import { checkAccessibility } from './a11y.mjs';
import { choosePlace } from './place.mjs';
import { messages, SHORT } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const BASE = process.env.MARKX_WEB_ORIGIN || 'http://localhost:3000';
const SHOTS = process.argv[2] || '.';
mkdirSync(SHOTS, { recursive: true });
const SHOP_PHONES = { 'Merkato Mobile': '0911000901', 'Bole Phone House': '0911000902', 'Piassa Electronics': '0911000903' };

function expect(condition, message) {
  if (!condition) throw new Error(message);
}

function caller(page) {
  return (method, path, body) => page.evaluate(async ([m, p, b]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const r = await fetch(p, { method: m, cache: 'no-store', headers: { 'Content-Type': 'application/json', 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf }, body: b ? JSON.stringify(b) : undefined });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, path, body]);
}

async function signInByCode(page, phone) {
  await page.goto(`${BASE}/en/sign-in`);
  const call = caller(page);
  const asked = await call('POST', '/api/v1/auth/otp/request', { phone, language: 'en' });
  expect(asked.status === 200 || asked.status === 202, `code for ${phone}: ${asked.status} ${JSON.stringify(asked.body)}`);
  const inbox = (await call('GET', `/api/v1/dev/sms-inbox?phone=${phone}`)).body;
  const verified = await call('POST', '/api/v1/auth/otp/verify', { phone, code: inbox.at(-1).text.match(/\b\d{6}\b/)[0] });
  expect(verified.status === 200, `sign-in ${phone}: ${verified.status}`);
  return call;
}

async function fits(page, label) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide <= 0, `${label} is ${wide}px wider than the screen`);
}

const browser = await chromium.launch();
const errors = [];
const watch = (page, who) => page.on('console', (m) => { if (m.type() === 'error' && !/_rsc=|404 \(Not Found\)/.test(m.text())) errors.push(`${who}: ${m.text().slice(0, 120)}`); });
try {
  const guest = await (await browser.newContext({ viewport: { width: 360, height: 800 } })).newPage();
  watch(guest, 'guest');
  const call = caller(guest);

  // 1. The visitor puts a phone a shop delivers to Bole by its own rider in the cart.
  await guest.goto(`${BASE}/en/p/tecno-spark-20?zone=bole`);
  const listed = await call('GET', '/api/v1/catalog/products/tecno-spark-20/offers?zone=bole');
  const offer = listed.body.offers.find((o) => o.delivery_method === 'seller_rider' && o.in_stock);
  expect(offer, `no offer delivered by a rider: ${JSON.stringify(listed.body)}`);
  expect((await call('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 })).status === 200, 'cart');
  console.log(`1 in the cart: a Tecno Spark 20 from ${offer.store_name}, delivered by its rider`);

  // 2. The cart's checkout leads to sign-in, which offers ordering as a guest.
  await guest.goto(`${BASE}/en/cart`);
  await guest.getByRole('link', { name: 'Continue to checkout' }).click();
  await guest.waitForURL(/\/en\/sign-in/);
  await guest.getByRole('heading', { name: messages('en').guest.noTelegram }).waitFor();
  await checkAccessibility(guest, 'sign-in with the guest option (en)');
  await fits(guest, '/en/sign-in with the guest option');
  await guest.getByRole('link', { name: 'Order as a guest' }).click();
  await guest.waitForURL(/\/en\/checkout\/guest$/);
  await guest.getByRole('heading', { name: 'Order as a guest', level: 1 }).waitFor();
  await checkAccessibility(guest, 'guest checkout, empty (en)');
  await fits(guest, '/en/checkout/guest');
  console.log('2 sign-in offers "Order as a guest"; the guest page opens at 360 px');

  // 3. Name, address and phone; brought to the door.
  await guest.fill('input[name=recipient]', 'Journey Guest Abebe');
  const number = `0911${String(Math.floor(Math.random() * 1e6)).padStart(6, '0')}`;
  await guest.fill('input[name=phone]', number);
  await choosePlace(guest, 'Bole Medhanialem');
  await guest.fill('input[name=landmark]', 'Opposite the journey test kiosk, green door');
  // Since D-182 a guest may also pick it up at the shop; what is brought stays the first choice.
  await guest.getByText('Collect at the shop').waitFor();
  expect(await guest.getByText('As a guest you have your goods delivered.').count() === 0, 'a guest reads that goods are delivered only');
  expect(await guest.getByLabel(/Collect at the shop/).isChecked() === false, 'collection is chosen although the shop brings it');
  await guest.getByText('ETB 50,000').first().waitFor();
  await guest.getByRole('button', { name: 'Review' }).click();
  await guest.getByText('Grand total').waitFor();
  // C-27 (D-110): the notice before ordering, with the guest's way to raise a problem.
  const notice = guest.getByRole('region', { name: 'Before you place your order' });
  await notice.waitFor();
  const points = await notice.locator('li').allInnerTexts();
  expect(points.length === 4, `the notice before ordering has ${points.length} points`);
  expect(points[0].startsWith('You are buying from '), `the notice does not say who sells: ${points[0]}`);
  expect(points[3].startsWith('If there is a problem after you receive the goods') && points[3].includes("your order's link"), `the notice gives a guest the wrong way to raise a problem: ${points[3]}`);
  await checkAccessibility(guest, 'guest checkout, review (en)');
  await guest.screenshot({ path: join(SHOTS, 'guest-review-en.png'), fullPage: true });
  await guest.getByRole('button', { name: 'Place order' }).click();
  const placed = guest.getByRole('heading', { name: new RegExp(String.raw`Your order ${SHORT}-[A-Z0-9]{6} is placed\.`) });
  const refusal = guest.locator('main [role=alert]');
  await placed.or(refusal).first().waitFor();
  if (await refusal.count()) {
    await guest.screenshot({ path: join(SHOTS, 'guest-refused.png'), fullPage: true });
    throw new Error(`the guest order was refused: ${await refusal.first().innerText()}`);
  }
  const code = (await placed.innerText()).match(new RegExp(String.raw`${SHORT}-[A-Z0-9]{6}`))[0];
  await guest.getByText('Keep your order. Without its link you cannot follow it').waitFor();
  const link = await guest.locator('[data-guest-link]').innerText();
  expect(new RegExp(`^${BASE}/en/track/[0-9a-f-]{36}\\?expires=\\d+&signature=[A-Za-z0-9_-]{43}$`).test(link), `link: ${link}`);
  await checkAccessibility(guest, 'guest checkout, placed (en)');
  await fits(guest, 'guest checkout, placed');
  await guest.screenshot({ path: join(SHOTS, 'guest-placed-en.png'), fullPage: true });
  console.log(`3 ${code} placed as a guest; the page gives the tracking link to keep`);

  // 4. Nothing more: no session, no account opened, nothing of the demo buyer's.
  // Asked with the guest browser's own cookies, from outside the page, so the
  // expected "401" is not counted as a console error.
  const cookies = await guest.context().cookies();
  expect(!cookies.some((c) => c.name === 'markx_session'), 'a session cookie was set');
  const asked = await fetch(`${BASE}/api/v1/me`, { headers: { cookie: cookies.map((c) => `${c.name}=${c.value}`).join('; ') } });
  expect(asked.status === 401, `the guest was signed in: ${asked.status}`);
  await guest.getByRole('link', { name: 'Open your order page' }).click();
  await guest.waitForURL(/\/en\/track\//);
  await guest.getByText('You ordered as a guest.').waitFor();
  const page = await guest.locator('main').innerText();
  expect(page.includes(code) && !page.includes('Demo Buyer') && !page.includes('demo building'), 'the guest page shows the demo buyer or misses the order');
  expect(await guest.locator('[data-handover-code]').count() === 0, 'a code before the parcel is ready');
  // Before the shop answers, the one action a guest has: cancelling (F-28, D-109).
  await guest.getByRole('button', { name: 'Cancel this part' }).waitFor();
  await checkAccessibility(guest, 'guest tracking page, placed (en)');
  await fits(guest, 'guest tracking page');
  console.log('4 no session, no account; the link shows the order, nothing of the demo buyer, and a cancel until the shop answers');

  // 5. The shop accepts, packs and sends it; the guest's link shows the code.
  const shopPage = await (await browser.newContext({ viewport: { width: 360, height: 800 } })).newPage();
  watch(shopPage, 'shop');
  const asShop = await signInByCode(shopPage, SHOP_PHONES[offer.store_name]);
  const me = (await asShop('GET', '/api/v1/me')).body;
  const sellerId = me.sellers?.[0]?.seller_id;
  expect(sellerId, `the shop's seller id: ${JSON.stringify(me)}`);
  const rows = (await asShop('GET', `/api/v1/seller/${sellerId}/orders`)).body;
  const part = rows.find((row) => row.order_code === code);
  expect(part && part.buyer === null, `the shop's view before accepting: ${JSON.stringify(part)}`);
  const base = `/api/v1/seller/${sellerId}/orders/${part.id}`;
  for (const [step, body] of [['confirm'], ['ready'], ['dispatch', { rider_name: 'Journey Rider', rider_phone: '0922000111' }]]) {
    const done = await asShop('POST', `${base}/${step}`, body);
    expect(done.status === 200, `${step}: ${done.status} ${JSON.stringify(done.body)}`);
  }
  const seen = (await asShop('GET', base)).body;
  expect(seen.buyer?.recipient_name === 'Journey Guest Abebe' && seen.buyer?.phone === `+251${number.slice(1)}`, `the shop sees the guest as any buyer: ${JSON.stringify(seen.buyer)}`);
  await guest.reload();
  const shown = guest.locator('[data-handover-code]');
  await shown.waitFor();
  const handover = (await shown.innerText()).match(/\b\d{6}\b/)[0];
  await guest.getByText('Give this code only after you have inspected the goods').waitFor();
  expect(await guest.getByRole('button', { name: 'Cancel this part' }).count() === 0, 'a cancel button after the shop answered');
  await checkAccessibility(guest, 'guest tracking page, on the way (en)');
  await guest.screenshot({ path: join(SHOTS, 'guest-handover-code-en.png'), fullPage: true });
  console.log('5 the shop accepted and sent it; the guest\'s link shows the handover code');

  // 6. At the door: the guest gives the code; the shop enters it.
  const handed = await asShop('POST', `${base}/handover`, { code: handover });
  expect(handed.status === 200 && handed.body.status === 'delivered', `handover: ${handed.status} ${JSON.stringify(handed.body)}`);
  await guest.reload();
  await guest.getByText('Delivered').first().waitFor();
  expect(await guest.locator('[data-handover-code]').count() === 0, 'the code is still shown after the handover');
  console.log('6 handed over with the code; the link shows it delivered');

  // 7. The same pages in Amharic, from a fresh visitor.
  const amharic = await (await browser.newContext({ viewport: { width: 360, height: 800 } })).newPage();
  watch(amharic, 'amharic');
  await amharic.goto(`${BASE}/am/sign-in`);
  await amharic.getByRole('link', { name: 'እንደ እንግዳ ይዘዙ' }).click();
  await amharic.waitForURL(/\/am\/checkout\/guest$/);
  await amharic.getByRole('heading', { name: 'እንደ እንግዳ ይዘዙ', level: 1 }).waitFor();
  await checkAccessibility(amharic, 'guest checkout (am)');
  await fits(amharic, '/am/checkout/guest');
  await amharic.goto(link.replace('/en/track/', '/am/track/'));
  await amharic.getByText('እንደ እንግዳ አዝዘዋል።').waitFor();
  await checkAccessibility(amharic, 'guest tracking page (am)');
  await fits(amharic, '/am/track');
  await amharic.screenshot({ path: join(SHOTS, 'guest-tracking-am.png'), fullPage: true });
  console.log('7 the guest pages in Amharic');

  // 8. A second guest order, cancelled from its link before the shop answers
  // (F-28, D-109): offered in Amharic too, the page asks once more, the
  // shop's stock is back at once, and the button is gone. The journeys before
  // this one may have sold the first phone out, so it takes any phone still
  // in stock that a shop's rider delivers, within a guest's ETB 50,000.
  const second = await (await browser.newContext({ viewport: { width: 360, height: 800 } })).newPage();
  watch(second, 'second guest');
  const callSecond = caller(second);
  await second.goto(`${BASE}/en/checkout/guest`);
  let other = null;
  for (const slug of ['infinix-hot-40i', 'samsung-galaxy-a16', 'xiaomi-redmi-13c', 'tecno-spark-20']) {
    const found = await callSecond('GET', `/api/v1/catalog/products/${slug}/offers?zone=bole`);
    other = found.body?.offers?.find((o) => o.delivery_method === 'seller_rider' && o.in_stock && o.total_santim <= 5_000_000);
    if (other) break;
  }
  expect(other, 'no phone left in stock that a rider delivers, for the second guest order');
  const asOtherShop = other.store_name === offer.store_name ? asShop : await signInByCode(await (await browser.newContext({ viewport: { width: 360, height: 800 } })).newPage(), SHOP_PHONES[other.store_name]);
  const otherSellerId = other.store_name === offer.store_name ? sellerId : (await asOtherShop('GET', '/api/v1/me')).body.sellers?.[0]?.seller_id;
  expect(otherSellerId, `the seller id of ${other.store_name}`);
  expect((await callSecond('PUT', `/api/v1/cart/items/${other.id}`, { quantity: 1 })).status === 200, 'second cart');
  await second.reload();
  await second.fill('input[name=recipient]', 'Journey Guest Almaz');
  await second.fill('input[name=phone]', `0911${String(Math.floor(Math.random() * 1e6)).padStart(6, '0')}`);
  await choosePlace(second, 'Bole Medhanialem');
  await second.fill('input[name=landmark]', 'Beside the journey test kiosk, blue door');
  await second.getByRole('button', { name: 'Review' }).click();
  await second.getByText('Grand total').waitFor();
  await second.getByRole('button', { name: 'Place order' }).click();
  const secondPlaced = second.getByRole('heading', { name: new RegExp(String.raw`Your order ${SHORT}-[A-Z0-9]{6} is placed\.`) });
  const secondRefusal = second.locator('main [role=alert]');
  await secondPlaced.or(secondRefusal).first().waitFor();
  if (await secondRefusal.count()) throw new Error(`the second guest order was refused: ${await secondRefusal.first().innerText()}`);
  const secondCode = (await secondPlaced.innerText()).match(new RegExp(String.raw`${SHORT}-[A-Z0-9]{6}`))[0];
  const secondLink = await second.locator('[data-guest-link]').innerText();
  const held = async () => (await asOtherShop('GET', `/api/v1/seller/${otherSellerId}/offers`)).body.find((o) => o.id === other.id)?.reserved;
  const heldPlaced = await held();
  expect(Number.isInteger(heldPlaced) && heldPlaced >= 1, `the shop's offer holds nothing for the order: ${heldPlaced}`);
  await second.goto(secondLink.replace('/en/track/', '/am/track/'));
  await second.getByRole('button', { name: 'ይህን ክፍል ሰርዝ' }).waitFor();
  await second.getByText('ሱቁ መልስ እስኪሰጥ ድረስ').waitFor();
  await checkAccessibility(second, 'guest tracking page with its cancel (am)');
  await second.goto(secondLink);
  await second.getByRole('button', { name: 'Cancel this part' }).click();
  await second.getByText(`Cancel your order from ${other.store_name}?`).waitFor();
  await checkAccessibility(second, 'guest tracking page, asking before it cancels (en)');
  await fits(second, 'guest tracking page, asking before it cancels');
  await second.getByRole('button', { name: 'Yes, cancel it' }).click();
  await second.getByText('Cancelled', { exact: true }).first().waitFor();
  expect(await second.getByRole('button', { name: 'Cancel this part' }).count() === 0, 'the cancel button stayed after cancelling');
  const heldAfter = await held();
  expect(heldAfter === heldPlaced - 1, `the stock was not back at once: ${heldPlaced} held, then ${heldAfter}`);
  const cancelledRow = (await asOtherShop('GET', `/api/v1/seller/${otherSellerId}/orders`)).body.find((row) => row.order_code === secondCode);
  expect(cancelledRow?.status === 'cancelled', `the shop's view of the cancelled order: ${JSON.stringify(cancelledRow)}`);
  await second.screenshot({ path: join(SHOTS, 'guest-cancelled-en.png'), fullPage: true });
  console.log(`8 ${secondCode} cancelled from its link before the shop answered; the shop's stock was back at once`);

  // 9. On a slow phone the page is there before its scripts, and its frame is awake before the form (D-205). What
  // somebody types meanwhile, and the field they stand in, is not lost.
  for (const late of [40, 400, 900]) {
    const slow = await (await browser.newContext({ viewport: { width: 360, height: 800 }, serviceWorkers: 'block' })).newPage();
    let scripts = 0;
    await slow.route(/_next\/static\/.*\.js/, async (route) => {
      scripts += 1;
      await new Promise((go) => setTimeout(go, late + (scripts % 5) * 60));
      await route.continue().catch(() => {});
    });
    await slow.goto(`${BASE}/en`, { waitUntil: 'networkidle' });
    const added = await caller(slow)('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 });
    expect(added.status === 200, `the cart of a slow phone: ${added.status}`);
    const quoted = slow.waitForResponse((answer) => answer.url().includes('/checkout/guest/quote'));
    await slow.goto(`${BASE}/en/checkout/guest`, { waitUntil: 'commit' });
    await slow.locator('input[name=recipient]').fill('Slow Phone');
    await slow.waitForTimeout(late / 4);
    await slow.locator('input[name=phone]').fill('0911000977');
    await choosePlace(slow, 'Bole Medhanialem');
    await slow.locator('input[name=landmark]').fill('Demo building, second floor');
    await slow.getByRole('button', { name: 'Review', exact: true }).first().click();
    const answer = await quoted;
    const { guest: given } = answer.request().postDataJSON();
    expect(answer.status() === 200 && given.recipient_name === 'Slow Phone' && given.phone === '0911000977' && given.landmark === 'Demo building, second floor', `typed while the scripts came (${late} ms late): ${answer.status()} ${JSON.stringify(given)}`);
    await slow.context().close();
  }
  // And whoever changes their mind twice has what they chose last.
  {
    const slow = await (await browser.newContext({ viewport: { width: 360, height: 800 }, serviceWorkers: 'block' })).newPage();
    await slow.goto(`${BASE}/en`, { waitUntil: 'networkidle' });
    expect((await caller(slow)('PUT', `/api/v1/cart/items/${offer.id}`, { quantity: 1 })).status === 200, 'the cart of a slow phone');
    let come;
    const scripts = new Promise((go) => { come = go; });
    await slow.route(/_next\/static\/.*\.js/, async (route) => { await scripts; await route.continue().catch(() => {}); });
    await slow.goto(`${BASE}/en/checkout/guest`, { waitUntil: 'commit' });
    const [bring, collect] = [slow.getByLabel('Bring it to me'), slow.getByLabel('I pick everything up at the shop')];
    for (const one of [collect, bring, collect]) await one.click();
    come();
    await slow.locator('input[name=landmark]').waitFor({ state: 'detached' });
    await slow.waitForTimeout(500);
    expect(await collect.isChecked() && !(await bring.isChecked()), 'what was chosen last is not what stands there');
    await slow.context().close();
  }
  console.log('9 on a slow phone nothing is lost that was typed while the page woke up');
} finally {
  await browser.close();
}
console.log('console errors:', errors.length ? errors : 'none');
if (errors.length) process.exit(1);
