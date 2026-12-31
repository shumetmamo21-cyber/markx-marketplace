// A shop is told before its products are hidden, and one press keeps them
// (D-139), against a running API (8000) and web app (3000) filled by
// scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/prices-confirmed.mjs [screenshot-folder]
//
// 1. A shop whose prices were confirmed twelve days ago reads at the top of its
//    Seller centre how many products will be hidden, and when; one of them hidden
//    already: both.
// 2. The message in MarkX says the same, and leads to its products.
// 3. Staff see the shop among those to call, with its number, and no button that
//    confirms a price.
// 4. One press: the products are back, and the words are gone.
//
// English and Amharic, a phone's and a desktop's screen, axe.
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';

import { BASE, caller, expect, inBothLanguages, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';
import { BRAND } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
// The days that nobody can wait for in a test.
const python = (script, ...given) => {
  const done = spawnSync('uv', ['run', 'python', '-c', `import sys, uuid
from datetime import UTC, datetime, timedelta
from sqlalchemy import select, update
from markx.core.db import session_scope
from markx.offers import reminders
from markx.offers.models import Inventory, Offer
shop = uuid.UUID(sys.argv[1])
now = datetime.now(UTC)
with session_scope() as db:
    ${script}`, ...given], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `the preparation: ${done.stderr.slice(-800)}`);
  return done.stdout.trim();
};

const browser = await chromium.launch();
try {
  const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  watch(page, 'the shop');
  await page.goto(`${BASE}/en/sign-in?next=/en/cart`);
  await signIn(page, SHOPS['piassa-electronics']);
  await page.waitForURL(`${BASE}/en/cart`);
  const asShop = caller(page);
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === 'piassa-electronics').seller_id;
  const centre = `/seller/${sellerId}`;
  const says = (one) => main(one).locator('[data-prices] section');
  const did = (one) => main(one).locator('[data-prices]').getByRole('status');

  // 1. Twelve days.
  expect((await asShop('POST', `/api/v1/seller/${sellerId}/offers/check-in`, {})).status === 200, 'the first confirmation');
  await page.goto(`${BASE}/en${centre}`);
  expect(await says(page).count() === 0, 'a shop with fresh prices is warned');
  const count = Number(python(`db.execute(update(Offer).where(Offer.seller_id == shop, Offer.status == 'active').values(price_confirmed_at=now - timedelta(days=12)))
    print(reminders.where_it_stands(db, shop, now).soon)`, sellerId));
  expect(count >= 2, `the demo shop has ${count} products on sale`);
  await inBothLanguages(page, centre, says, 'the first warning', { shots, name: 'prices-ending' });
  await page.goto(`${BASE}/en${centre}`);
  expect((await says(page).innerText()).match(new RegExp(`From .* buyers can no longer order ${count} of your products`)), await says(page).innerText());
  python(`one = db.scalars(select(Offer.id).join(Inventory, Inventory.offer_id == Offer.id).where(Offer.seller_id == shop, Offer.status == 'active', Inventory.on_hand > Inventory.reserved).order_by(Offer.id).limit(1)).one()
    db.execute(update(Offer).where(Offer.id == one).values(status='stale', price_confirmed_at=now - timedelta(days=15)))
    db.flush()
    print(reminders.where_it_stands(db, shop, now).hidden)`, sellerId);
  await inBothLanguages(page, centre, says, 'one is hidden', { shots, name: 'prices-hidden' });
  console.log('1 the Seller centre says how many products are hidden, how many will be, and when');

  // 2. The message, by day.
  python('print(reminders.send_price_reminders(db, now if reminders.may_send(now) else reminders.next_opening(now)))', sellerId);
  const message = (one, lang) => main(one).locator(`a[href="/${lang}${centre}/offers"]`);
  await inBothLanguages(page, '/account?show=messages', message, `the message in ${BRAND}`, { shots, name: 'prices-message' });
  await page.goto(`${BASE}/en/account?show=messages`);
  await message(page, 'en').first().click();
  await page.waitForURL(`${BASE}/en${centre}/offers`);
  await main(page).getByRole('button', { name: 'All my prices and stock are still right' }).waitFor();
  console.log('2 the message says the same and leads to where one press confirms them');

  // 3. Staff.
  const staff = await (await browser.newContext({ viewport: { width: 1280, height: 900 }, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  watch(staff, 'staff');
  const refusals = await signInStaff(staff, TOTP);
  const mine = (one) => main(one).locator('[data-shops-to-call] li').filter({ hasText: 'Piassa' });
  await inBothLanguages(staff, '/admin/shops-to-call', mine, 'the shops to call', { shots, name: 'shops-to-call' });
  expect(await mine(staff).locator('a[href^="tel:+251"]').count() === 1, 'the shop cannot be called');
  expect(await main(staff).locator('[data-shops-to-call]').getByRole('button').count() === 0, 'staff can press something there');
  console.log('3 staff see the shop and how to call it, and cannot confirm its prices');

  // 4. One press.
  await page.goto(`${BASE}/en${centre}`);
  await says(page).getByRole('button', { name: 'All my prices and stock are still right' }).click();
  await did(page).filter({ hasText: /Offers confirmed: \d+/ }).waitFor();
  // The page is read anew after the press: what it did stays, and the box is gone.
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(1500);
  expect(/Offers confirmed: \d+/.test(await did(page).innerText()), 'what the press did is gone');
  expect(await did(page).evaluate((line) => line === document.activeElement), 'whoever hears the page read is not taken there');
  expect(await says(page).count() === 0, 'the box stays after the press');
  await page.reload();
  await main(page).getByRole('heading', { level: 1 }).waitFor();
  expect(await says(page).count() === 0, 'the words stay after the press');
  expect(python('print(reminders.where_it_stands(db, shop, now).template)', sellerId) === 'None', 'a product is still hidden');
  console.log('4 one press brings them back, and the words are gone');

  nothingElseWentWrong(Array.from({ length: refusals }, () => ['staff', 401]));
  console.log('A SHOP IS TOLD BEFORE ITS PRODUCTS ARE HIDDEN: ALL PASSED');
} finally {
  await browser.close();
}
