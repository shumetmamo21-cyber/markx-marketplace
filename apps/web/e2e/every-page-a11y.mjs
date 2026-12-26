// Every page of the site, in English and in Amharic, checked for the
// founder's white and green (D-113) and by axe, in a real browser against a
// running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO
// data):
//
//   MARKX_DEMO_TOTP_SECRET=SECRET node e2e/every-page-a11y.mjs [screenshot-folder]
//
// A visitor, the demo buyer, a demo shop and the super administrator each
// open every page they can reach, once in each language, on a 360 px phone.
// On each page: axe finds no WCAG 2.1 A or AA violation (colour contrast
// included, D-100), nothing is drawn in the old yellow, and every filled
// button is green, white or light green, or red (danger only, D-113). The
// journey changes nothing but the buyer's cart, which it empties again.
import { createHmac } from 'node:crypto';
import { createRequire } from 'node:module';

import { checkAccessibility } from './a11y.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const BASE = process.env.MARKX_WEB_ORIGIN || 'http://localhost:3000';
const SECRET = process.env.MARKX_DEMO_TOTP_SECRET;
if (!SECRET) throw new Error('set MARKX_DEMO_TOTP_SECRET to the demo staff authenticator secret');
const shots = process.argv[2];
const BUYER = '0911000950';
const SHOP = '0911000901';
const LANGS = ['en', 'am'];

// The founder's colours as the browser reports them (src/lib/theme.ts).
const GREEN = 'rgb(17, 105, 78)';
const DARK_GREEN = 'rgb(11, 79, 58)';
const LIGHT_GREEN = 'rgb(231, 244, 238)';
const WHITE = 'rgb(255, 255, 255)';
const RED = 'rgb(185, 58, 38)';
const BUTTON_FILLS = new Set([GREEN, DARK_GREEN, LIGHT_GREEN, WHITE, RED, 'rgba(0, 0, 0, 0)']);
const OLD_YELLOW = 'rgb(245, 183, 0)';

function expect(condition, message) {
  if (!condition) throw new Error(message);
}

/** RFC 6238: the current six-digit code for a base-32 secret. */
function totp(secret) {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  const bits = [...secret.replace(/=+$/, '').toUpperCase()].map((c) => alphabet.indexOf(c).toString(2).padStart(5, '0')).join('');
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
  const mac = createHmac('sha1', key).update(counter).digest();
  const offset = mac[mac.length - 1] & 0xf;
  return ((mac.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).toString().padStart(6, '0');
}

function caller(page) {
  return (method, path, body) => page.evaluate(async ([m, p, b]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const r = await fetch(p, { method: m, cache: 'no-store', headers: { 'Content-Type': 'application/json', 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf }, body: b ? JSON.stringify(b) : undefined });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, path, body]);
}

let signingIn = false;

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

async function staffSignIn(page) {
  await page.goto(`${BASE}/en/admin`);
  await page.waitForURL(/\/en\/admin\/sign-in$/);
  await page.fill('input[name=phone]', '0911000900');
  await page.fill('input[name=password]', process.env.MARKX_DEMO_STAFF_PASSWORD || 'demo-only-staff-password-1');
  signingIn = true;
  for (let attempt = 1; ; attempt++) {
    await page.fill('input[name=totp]', totp(SECRET));
    await page.getByRole('button', { name: 'Sign in' }).click();
    // A code already used in this 30-second step (by an earlier journey) is
    // refused once as a replay; the next one is then tried.
    const refusal = page.locator('form [role=alert]');
    const outcome = await Promise.race([
      page.waitForURL(/\/en\/admin(?!\/sign-in)/, { waitUntil: 'commit' }).then(() => 'in'),
      refusal.waitFor().then(() => 'refused'),
    ]);
    if (outcome === 'in') {
      signingIn = false;
      return caller(page);
    }
    expect(attempt < 2, `staff sign-in refused: ${await refusal.innerText()}`);
    await page.waitForTimeout(30_000 - (Date.now() % 30_000) + 1_000);
  }
}

/** Nothing in the old yellow; every filled button in the founder's colours. */
async function checkColours(page, label) {
  const found = await page.evaluate(([yellow]) => {
    const yellowAt = [];
    for (const el of document.querySelectorAll('body *')) {
      const style = getComputedStyle(el);
      if ([style.color, style.backgroundColor, style.borderTopColor, style.outlineColor].includes(yellow)) yellowAt.push(el.tagName.toLowerCase());
    }
    const buttons = [...document.querySelectorAll('button, input[type=submit], a[role=button]')]
      .filter((el) => el.getClientRects().length > 0)
      .map((el) => ({ fill: getComputedStyle(el).backgroundColor, text: (el.textContent || el.getAttribute('value') || '').trim().slice(0, 40) }));
    return { yellowAt, buttons };
  }, [OLD_YELLOW]);
  expect(found.yellowAt.length === 0, `${label}: the old yellow is still drawn on ${found.yellowAt.slice(0, 5).join(', ')}`);
  const odd = found.buttons.filter((b) => !BUTTON_FILLS.has(b.fill));
  expect(odd.length === 0, `${label}: buttons not in the founder's colours: ${odd.slice(0, 5).map((b) => `"${b.text}" ${b.fill}`).join('; ')}`);
  return found.buttons.filter((b) => b.fill === GREEN).length;
}

(async () => {
  const browser = await chromium.launch();
  const errors = [];
  const watch = (page, who) => page.on('console', (m) => {
    // A page that answers 404 on purpose (the missing page) logs it.
    if (m.type() !== 'error' || /_rsc=|404 \(Not Found\)/.test(m.text())) return;
    if (signingIn && /401 \(Unauthorized\)/.test(m.text())) return;
    errors.push(`${who}: ${m.text().slice(0, 140)}`);
  });
  const phone = { viewport: { width: 360, height: 800 } };
  let checked = 0;
  let greenButtons = 0;

  async function sweep(page, who, paths, { status = 200 } = {}) {
    for (const lang of LANGS) {
      for (const path of paths) {
        const url = `/${lang}${path}`;
        const response = await page.goto(`${BASE}${url}`);
        expect(response.status() === status, `${who} ${url} answered ${response.status()}`);
        await page.waitForLoadState('networkidle');
        await checkAccessibility(page, `${who} ${url}`);
        greenButtons += await checkColours(page, `${who} ${url}`);
        checked += 1;
      }
    }
  }

  // 1. A visitor: the shop pages, a product, a shop, the cart and sign-in;
  // D-119: making an account and "Forgot password"; D-122: the two pages a
  // link by email opens, here without one (e2e/email-links.mjs has the rest).
  const visitor = await (await browser.newContext(phone)).newPage();
  watch(visitor, 'visitor');
  const product = 'samsung-galaxy-a16';
  const store = 'merkato-mobile';
  await sweep(visitor, 'visitor', [
    '', '/search', '/search?q=samsung', '/c/phones', `/p/${product}`, `/p/${product}/share`,
    `/s/${store}`, `/s/${store}/share`, '/cart', '/sign-in', '/checkout/guest', '/admin/sign-in', '/admin/new-authenticator', '/rider',
    '/banned-items', '/help', '/selling', '/register', '/forgot-password', '/confirm-email', '/reset-password', '/invitation', '/keep-telegram',
    // D-123: every category, with its picture.
    '/categories',
    // D-153: the rules of MarkX, each once it is published.
    ...(await (await visitor.request.get(`${BASE}/api/v1/rules`)).json()).map(({ kind }) => `/rules/${kind}`),
  ]);
  await sweep(visitor, 'visitor', ['/p/no-such-product-for-the-a11y-journey'], { status: 404 });
  if (shots) await visitor.screenshot({ path: `${shots}/a11y-home.png`, fullPage: true });
  console.log('1 visitor pages checked in English and Amharic');

  // 2. The demo buyer: with one phone in the cart, the cart and checkout;
  // the account, orders and reviews pages. The cart is emptied again.
  const buyer = await (await browser.newContext(phone)).newPage();
  watch(buyer, 'buyer');
  const asBuyer = await signInByCode(buyer, BUYER);
  const offers = (await asBuyer('GET', `/api/v1/catalog/products/${product}/offers`)).body.offers.filter((o) => o.in_stock);
  expect(offers.length, 'no demo offer of the Samsung has stock left');
  expect((await asBuyer('PUT', `/api/v1/cart/items/${offers[0].id}`, { quantity: 1 })).status === 200, 'put a phone in the cart');
  const orders = (await asBuyer('GET', '/api/v1/me/orders')).body;
  await sweep(buyer, 'buyer', ['/cart', '/checkout', '/account', '/orders', '/reviews', ...(orders.length ? [`/orders/${orders[0].id}`] : [])]);
  expect((await asBuyer('DELETE', '/api/v1/cart')).status === 200, 'empty the cart again');
  console.log(`2 buyer pages checked in English and Amharic${orders.length ? ', an order page included' : ' (no order yet)'}`);

  // 3. A demo shop: every page of its seller area.
  const shop = await (await browser.newContext(phone)).newPage();
  watch(shop, 'shop');
  const asShop = await signInByCode(shop, SHOP);
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((m) => m.store_slug === store).seller_id;
  const productId = (await asShop('GET', '/api/v1/catalog/products/xiaomi-redmi-13c?lang=en')).body.id;
  const shopOrders = (await asShop('GET', `/api/v1/seller/${sellerId}/orders`)).body;
  // D-114: the shop's own listings, and one of them when the shop has any.
  const listings = (await asShop('GET', `/api/v1/seller/${sellerId}/listings`)).body;
  const shopBills = (await asShop('GET', `/api/v1/seller/${sellerId}/bills`)).body.bills;
  const base = `/seller/${sellerId}`;
  await sweep(shop, 'shop', [
    '/seller', base, `${base}/orders`, `${base}/offers`, `${base}/offers/new`, `${base}/offers/propose`,
    `${base}/offers/propose?category=phones`, `${base}/photos/${productId}`, `${base}/customers`, `${base}/reviews`,
    `${base}/performance`, `${base}/store`, `${base}/team`, `${base}/documents`, `${base}/legal`, `${base}/buyers-pay`, `${base}/payout`,
    ...(shopOrders.length ? [`${base}/orders/${shopOrders[0].id}`] : []),
    `${base}/listings`, `${base}/listings/new`, ...(listings.length ? [`${base}/listings/${listings[0].product_id}`] : []),
    // D-116: MarkX's monthly fee bills, and one when the shop has any.
    `${base}/bills`, ...(shopBills.length ? [`${base}/bills/${shopBills[0].id}`] : []),
    // D-140: what buyers look for.
    `${base}/wishes`,
  ]);
  console.log(`3 shop pages checked in English and Amharic${shopOrders.length ? ', an order page included' : ''}`);

  // 4. The super administrator: every staff page.
  const staff = await (await browser.newContext(phone)).newPage();
  watch(staff, 'staff');
  const asStaff = await staffSignIn(staff);
  const sellers = (await asStaff('GET', '/api/v1/admin/sellers?limit=5')).body;
  const sellerRows = Array.isArray(sellers) ? sellers : (sellers?.items ?? []);
  const staffProducts = (await asStaff('GET', '/api/v1/admin/catalog/products?status=approved&limit=5&lang=en')).body;
  const staffBills = (await asStaff('GET', '/api/v1/admin/bills')).body.bills;
  await sweep(staff, 'staff', [
    '/admin', '/admin/more', '/admin/problems', '/admin/orders', '/admin/dispatch', '/admin/dashboard', '/admin/sellers',
    '/admin/invitations', '/admin/catalog', '/admin/products', '/admin/products?missing_photo=1', '/admin/products/new',
    '/admin/products/new?category=phones', '/admin/setup', '/admin/listings', '/admin/listings?product=xiaomi-redmi-13c',
    '/admin/pictures', '/admin/pictures?product=xiaomi-redmi-13c', '/admin/reviews', '/admin/reports', '/admin/search',
    '/admin/audit', '/admin/exports', '/admin/ops', '/admin/delivery', '/admin/settings', '/admin/staff', '/admin/my-sign-in',
    // D-119: the account recovery tool.
    '/admin/accounts', '/admin/before-customers', '/admin/rules', '/admin/rules/privacy', '/admin/rules/privacy/print', '/admin/amharic', '/admin/amharic?chapter=2', '/admin/amharic/corrections', '/admin/amharic/corrections?state=taken', '/admin/data-requests', '/admin/data-requests?status=closed', '/admin/without-sale', '/admin/shops-to-call', '/admin/asked-for', '/admin/asked-for?status=to_call', '/admin/asked-for?status=answered',
    // D-116: the shops' monthly bills and MarkX's fee.
    '/admin/bills', '/admin/bills?status=draft', '/admin/fees', ...(staffBills.length ? [`/admin/bills/${staffBills[0].id}`] : []),
    ...(staffProducts.length ? [`/admin/products/${staffProducts[0].id}`] : []),
    ...(sellerRows.length ? [`/admin/sellers/${sellerRows[0].id}`] : []),
  ]);
  if (shots) await staff.screenshot({ path: `${shots}/a11y-admin-products.png`, fullPage: true });
  console.log('4 staff pages checked in English and Amharic');

  expect(greenButtons > 0, 'no green button was found on any page');
  console.log(`${checked} pages: no accessibility violation, no old yellow, every filled button in the founder's colours (${greenButtons} green)`);
  console.log('console errors:', errors.length ? errors : 'none');
  await browser.close();
  if (errors.length) process.exit(1);
})().catch((e) => {
  console.error('FAILED', e.message);
  process.exit(1);
});
