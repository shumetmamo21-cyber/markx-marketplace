// The second look before real customers (D-133), on a 360-pixel phone with a
// touch screen, in a real browser against a running API (8000) and web app
// (3000) filled by scripts/seed_demo.py (DEMO data; the fake SMS sender):
//
//   node e2e/second-look.mjs [screenshot-folder]
//
// 1. Where buyers pay, and the payout account: an owner who signed in a while
//    ago signs in again and comes straight back; one whose account has a
//    password types it, also when the page was opened while no proof was
//    needed. A wrong one changes nothing.
// 2. The shop's offers: a unit is sold while the page is open. Saving only the
//    price then leaves the stock as it is, and what is typed and not saved
//    stays where it was typed.
// 3. "Sign out" that the server did not do says so, and works the next time.
// 4. A link of this site never ends on another one.
//
// English and Amharic. It leaves the demo shop as it was.
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

import { accessible, BASE, caller, expect, main, nothingElseWentWrong, PHONE, SHOPS, signIn, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const PASSWORD = 'a made-up demo password';
const words = Object.fromEntries(['en', 'am'].map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const button = (part, name) => part.getByRole('button', { name, exact: true });
/** `part` as it stands on the page, on the phone and on a computer. */
const shot = async (page, part, name) => {
  if (!shots) return;
  for (const [device, size] of [['desktop', { width: 1280, height: 800 }], ['phone', PHONE.viewport]]) {
    await page.setViewportSize(size);
    await part.evaluate((element) => element.scrollIntoView({ block: 'center' }));
    await page.waitForTimeout(150);
    await page.screenshot({ path: `${shots}/${name.replace('*', device)}.png` });
  }
};
/** What no page can do: time passes, or the account already has a password. */
const python = (script, ...given) => {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys, uuid
from datetime import UTC, datetime, timedelta
from sqlalchemy import update
from markx import registry
from markx.accounts.models import Session, User
from markx.core.db import session_scope
from markx.core.security import hash_password
who = uuid.UUID(sys.argv[1])
with session_scope() as db:
${script.split('\n').map((line) => `    ${line}`).join('\n')}`, ...given], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, done.stderr.slice(-600));
};
const anHourAgo = (who) => python('db.execute(update(Session).where(Session.user_id == who).values(created_at=datetime.now(UTC) - timedelta(hours=1), proved_at=None))', who);

const browser = await chromium.launch();
try {
  const context = await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) });
  const page = await context.newPage();
  watch(page, 'the owner');
  await page.goto(`${BASE}/en/sign-in?next=/en/cart`);
  await signIn(page, SHOPS['piassa-electronics']);
  await page.waitForURL(`${BASE}/en/cart`);
  const call = caller(page);
  const { id: owner, sellers } = (await call('GET', '/api/v1/me')).body;
  const shop = sellers.find((one) => one.store_slug === 'piassa-electronics').seller_id;
  const pay = `/seller/${shop}/buyers-pay`;
  const kept = async () => (await call('GET', `/api/v1/seller/${shop}/buyer-payment-account`)).body?.account_number ?? null;
  const fill = async (number) => {
    await main(page).locator('input[name=account_number]').fill(number);
    await main(page).locator('input[name=account_name]').fill('Piassa Electronics (DEMO)');
  };
  const save = () => button(main(page), words.en.digitalPay.save).tap();
  const field = main(page).locator('input[name=password]');

  // 1. Where money goes.
  anHourAgo(owner);
  for (const [path, name] of [[pay, 'buyers-pay'], [`/seller/${shop}/payout`, 'payout']]) {
    for (const lang of ['am', 'en']) {
      await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
      await main(page).getByText(words[lang].moneyProof.signInLead).waitFor();
      expect(await main(page).locator('button[type=submit]').count() === 0, `${name}: the form can be sent all the same`);
      await accessible(page, `${name}, sign in again (${lang})`);
      await shot(page, main(page).locator('[data-money-proof]'), `proof-sign-in-${name}-*-${lang}`);
    }
  }
  await page.goto(`${BASE}/en${pay}`, { waitUntil: 'networkidle' });
  await button(main(page), words.en.moneyProof.signInAgain).tap();
  await page.waitForURL(/\/en\/sign-in\?/);
  await signIn(page, SHOPS['piassa-electronics']);
  await page.waitForURL(`${BASE}/en${pay}`);
  const before = await kept();
  await fill('0911 000 771');
  await save();
  await main(page).getByText(words.en.digitalPay.saved).waitFor();
  expect((await kept()) === '+251911000771', 'signed in again, and it was not saved');
  // The account has a password, and the page is open since the sign-in was recent.
  await page.reload({ waitUntil: 'networkidle' });
  python(`db.execute(update(User).where(User.id == who).values(email=f"demo-{who}@example.com", password_hash=hash_password(${JSON.stringify(PASSWORD)}, min_length=10), password_changed_at=datetime.now(UTC)))`, owner);
  anHourAgo(owner);
  await fill('0911 000 772');
  await save();
  // Since D-190 the question itself comes, with its reason, and the keyboard stands in its field.
  await main(page).locator('[data-money-proof=password]').getByText(words.en.moneyProof.lead, { exact: true }).waitFor();
  await page.waitForFunction(() => document.activeElement?.getAttribute('name') === 'password');
  await field.fill('not the right one');
  await save();
  await main(page).getByRole('alert').getByText(words.en.apiErrors.current_password_wrong).waitFor();
  expect((await kept()) === '+251911000771', 'changed with a wrong password');
  await field.fill(PASSWORD);
  await save();
  await main(page).getByText(words.en.digitalPay.saved).waitFor();
  expect((await kept()) === '+251911000772', 'the right password did not change it');
  anHourAgo(owner); // the answer holds for ten minutes (D-190), and they are over
  for (const [path, name] of [[pay, 'buyers-pay'], [`/seller/${shop}/payout`, 'payout']]) {
    for (const lang of ['am', 'en']) {
      await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
      await main(page).getByText(words[lang].moneyProof.lead).waitFor();
      await accessible(page, `${name}, the password (${lang})`);
      await shot(page, main(page).locator('[data-money-proof]'), `proof-password-${name}-*-${lang}`);
    }
  }
  await main(page).locator('input[name=provider_name]').fill('Commercial Bank of Ethiopia (DEMO)');
  await main(page).locator('input[name=account_name]').fill('Piassa Electronics (DEMO)');
  await main(page).locator('input[name=account_number]').fill('1000123499999');
  await field.fill(PASSWORD);
  await button(main(page), words.en.seller.payoutSave).tap();
  await main(page).getByRole('status').getByText(words.en.seller.saved).waitFor();
  expect(!page.url().includes('?'), 'what was typed is in the address');
  console.log(`1 where money goes: asked who it is, by signing in again or the password; before it was ${before ?? 'empty'}`);

  // 2. A unit is sold while the page is open.
  await page.goto(`${BASE}/en/seller/${shop}/offers`, { waitUntil: 'networkidle' });
  const mine = async () => (await call('GET', `/api/v1/seller/${shop}/offers?lang=en`)).body;
  const offer = (await mine()).find((one) => one.status === 'active' && !one.digital_delivery && !one.made_to_order_days && one.on_hand >= 1 && one.on_hand >= one.reserved);
  expect(offer, `the demo shop has nothing with stock on sale: ${JSON.stringify((await mine()).map((one) => [one.product_name, one.status, one.on_hand, one.reserved]))}`);
  const row = main(page).locator('li').filter({ has: page.locator('input[name=stock]') }).filter({ hasText: offer.product_name }).filter({ hasText: offer.variant_label ?? '' }).first();
  const now = async () => (await mine()).find((one) => one.id === offer.id);
  const stock = row.locator('input[name=stock]');
  const price = row.locator('input[name=price]');
  const press = async () => {
    await button(row, words.en.seller.save).tap();
    await row.getByRole('status').getByText(words.en.seller.saved).waitFor();
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(1200);
  };
  const birr = offer.price_santim / 100;
  await stock.fill(String(offer.on_hand + 3));
  await press();
  expect((await now()).on_hand === offer.on_hand + 3, 'the stock was not saved');
  // Two are sold: the shop's own count goes down elsewhere.
  await call('PUT', `/api/v1/seller/${shop}/offers/${offer.id}/stock`, { on_hand: offer.on_hand + 1 });
  await price.fill(String(birr + 1));
  await press();
  expect((await stock.inputValue()) === String(offer.on_hand + 1), `the page still shows the stock that was typed: ${await stock.inputValue()}`);
  await price.fill(String(birr + 2));
  await press();
  expect((await now()).on_hand === offer.on_hand + 1, `saving a price put sold stock back: ${(await now()).on_hand}`);
  // What is typed and not saved is kept, whatever changes beside it.
  await price.fill(String(birr + 50));
  await call('PUT', `/api/v1/seller/${shop}/offers/${offer.id}/stock`, { on_hand: offer.on_hand });
  await button(row, words.en.seller.pause).tap();
  await button(row, words.en.seller.resume).waitFor();
  await page.waitForTimeout(1200);
  expect((await price.inputValue()) === String(birr + 50), 'the price that was typed is gone');
  expect((await stock.inputValue()) === String(offer.on_hand), 'the stock did not follow');
  await button(row, words.en.seller.resume).tap();
  await button(row, words.en.seller.pause).waitFor();
  await page.waitForTimeout(1200);
  await price.fill(String(birr));
  await press();
  expect((await now()).price_santim === offer.price_santim && (await now()).on_hand === offer.on_hand, 'the offer is not as it was');
  console.log('2 a sale while the offers are open: saving a price leaves the stock alone, and what is typed stays');

  // 3. "Sign out" that did not happen.
  const again = main(page).locator('[data-retry]');
  for (const lang of ['am', 'en']) {
    await page.goto(`${BASE}/${lang}/account?show=menu`, { waitUntil: 'networkidle' });
    await page.route('**/api/v1/auth/sign-out', (route) => route.fulfill({ status: 429, contentType: 'text/html', body: '<html>Too many</html>' }), { times: 1 });
    await button(main(page), words[lang].auth.signOut).tap();
    await again.waitFor();
    expect(page.url().includes('/account'), 'sent home as if signed out');
    expect((await call('GET', '/api/v1/me')).status === 200, 'the session is gone');
    await accessible(page, `signing out that did not happen (${lang})`);
    await shot(page, again, `sign-out-failed-*-${lang}`);
  }
  await again.tap();
  await page.waitForURL(`${BASE}/en`);
  expect((await call('GET', '/api/v1/me')).status === 401, 'still signed in');
  console.log('3 "Sign out" says when it did not happen, and works the next time');

  // 4. No link of this site leads to another. (The switch for smaller pictures, which went back to where
  // one came from, is gone: D-179.)
  for (const next of ['/.//evil.example/login', '/en/..//evil.example', '//evil.example', '/%2e//evil.example']) {
    const gone = await context.request.get(`${BASE}/en/lite?next=${encodeURIComponent(next)}`, { maxRedirects: 0 });
    expect(gone.status() === 404 && !gone.headers().location, `the switch that is gone leads to ${gone.headers().location} (${gone.status()})`);
    // Nor does any way on from the sign-in page, which keeps where somebody was going.
    await page.goto(`${BASE}/en/sign-in?next=${encodeURIComponent(next)}`);
    const away = await page.locator('main a').evaluateAll((links) => links.map((link) => link.href).filter((href) => /evil/.test(decodeURIComponent(href))));
    expect(away.length === 0, `${next} leads from the sign-in page to ${away.join(', ')}`);
  }
  console.log('4 no link of this site leads to another one');

  python('db.execute(update(User).where(User.id == who).values(email=None, password_hash=None, password_changed_at=None))', owner);
  nothingElseWentWrong([['the owner', 422], ['the owner', 400], ['the owner', 429], ['the owner', 429], ['the owner', 401]]);
  console.log('SECOND LOOK: ALL PASSED');
} finally {
  await browser.close();
}
