// Who asks for a product gets an answer (D-140), against a running API (8000) and
// web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/asked-for.mjs [screenshot-folder]
//
// 1. A search finds nothing. A guest asks for it and leaves a number; a buyer who is
//    signed in asks for the same, in other letters.
// 2. Staff read it once, with "2" beside it. The number is opened with a press.
// 3. Staff show it to shops in words of their own; a shop reads those words and the
//    number of people, and nothing else, and the way to add it.
// 4. "MarkX has it now", with the product: the buyer reads it among their messages and
//    it leads to the product; the shops' list is empty again. The guest is still to call,
//    until staff say that they did.
// 5. "Not yet", and later "MarkX has it now" after all (D-145): the buyer reads both, each
//    once, and staff see one answer, the better one.
//
// English and Amharic, a phone's and a desktop's screen, axe.
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { BASE, caller, expect, inBothLanguages, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';
import { BRAND } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
const run = randomInt(1e4, 1e5);
const WISH = `Injera Mitad ${run}`;
const LEFT = `09${randomInt(1e7, 1e8)}`;

const browser = await chromium.launch();
try {
  const phonePage = async (who) => {
    const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
    watch(page, who);
    return page;
  };
  const signedIn = async (who, phone) => {
    const page = await phonePage(who);
    await page.goto(`${BASE}/en/sign-in?next=/en/cart`);
    await signIn(page, phone);
    await page.waitForURL(`${BASE}/en/cart`);
    return page;
  };
  const ask = async (page, lang, words, phone) => {
    await page.goto(`${BASE}/${lang}/search?q=${encodeURIComponent(words)}`);
    const form = main(page).locator('form').filter({ has: page.locator('input[name="note"]') });
    await form.locator('input[name="note"]').fill('For a big family (DEMO)');
    if (phone) await form.locator('input[name="phone"]').fill(phone);
    await form.getByRole('button').click();
    await main(page).getByRole('status').filter({ hasText: lang === 'en' ? 'Your request was sent' : 'ጥያቄዎ ተልኳል' }).waitFor();
  };

  // 1. Asked for twice.
  const guest = await phonePage('a guest');
  await ask(guest, 'en', WISH, LEFT);
  const buyer = await signedIn('the buyer', `09${randomInt(1e7, 1e8)}`);
  await ask(buyer, 'am', WISH.toUpperCase());
  await inBothLanguages(guest, `/search?q=${encodeURIComponent(WISH)}`, (page) => main(page).locator('#request'), 'asking for it', { shots, name: 'asked-search' });
  console.log('1 a guest and a buyer asked for what a search did not find');

  // 2. Staff.
  const staff = await (await browser.newContext({ viewport: { width: 1280, height: 900 }, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  watch(staff, 'staff');
  const refusals = await signInStaff(staff, TOTP);
  const mine = (page) => main(page).locator('[data-asked] > li').filter({ hasText: new RegExp(`${run}`) });
  await staff.goto(`${BASE}/en/admin/asked-for`);
  expect((await mine(staff).innerText()).includes('Asked for by 2'), await mine(staff).innerText());
  expect(!(await staff.content()).includes(LEFT.slice(1)), 'the number is in the page before anybody asks for it');
  await inBothLanguages(staff, '/admin/asked-for', mine, 'what people ask for', { shots, name: 'asked-staff' });
  await mine(staff).getByRole('button', { name: 'Open the number' }).click();
  await mine(staff).locator(`a[href="tel:+251${LEFT.slice(1)}"]`).waitFor();
  console.log('2 staff read it once, with how many asked, and open the number with a press');

  // 3. Shops.
  await mine(staff).getByLabel('The words shops read').fill(`Electric injera pan ${run}`);
  await mine(staff).getByRole('button', { name: 'Show it to shops' }).click();
  const released = (page) => main(page).locator('[data-released] li').filter({ hasText: `Electric injera pan ${run}` });
  await released(staff).getByText('asked for by 2').waitFor();
  const shop = await signedIn('the shop', SHOPS['bole-phone-house']);
  const sellerId = (await caller(shop)('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === 'bole-phone-house').seller_id;
  const wish = (page) => main(page).locator('[data-wishes] li').filter({ hasText: `${run}` });
  await inBothLanguages(shop, `/seller/${sellerId}/wishes`, wish, 'what buyers look for', { shots, name: 'asked-shops' });
  await shop.goto(`${BASE}/en/seller/${sellerId}/wishes`);
  const read = await wish(shop).innerText();
  expect(read.replace(/\s+/g, ' ') === `Electric injera pan ${run} Asked for by 2 Do you have it? Add it`, read);
  await wish(shop).getByRole('link').click();
  await shop.waitForURL((url) => url.pathname === `/en/seller/${sellerId}/offers/new` && url.searchParams.get('q') === `Electric injera pan ${run}`);
  console.log('3 a shop reads the words staff chose and the number of people, and nothing else');

  // 4. The answer.
  const slug = (await (await fetch(`${BASE}/api/v1/search?q=a&lang=en`)).json()).results?.[0]?.slug ?? 'xiaomi-redmi-13c';
  await staff.goto(`${BASE}/en/admin/asked-for`);
  await mine(staff).getByRole('radio', { name: `${BRAND} has it now` }).check();
  await mine(staff).getByLabel('Address of the product’s page').fill(`${BASE}/en/p/${slug}`);
  await mine(staff).getByLabel('A short note to them (optional)').fill('Two shops have it (DEMO).');
  await mine(staff).getByRole('button', { name: 'Send this answer' }).click();
  await mine(staff).waitFor({ state: 'detached' });
  expect(await released(staff).count() === 0, `shops are still shown what ${BRAND} has`);
  await inBothLanguages(staff, '/admin/asked-for?status=to_call', mine, 'who waits for a call', { shots, name: 'asked-to-call' });
  await mine(staff).getByRole('button', { name: 'Open the number' }).click();
  await mine(staff).getByRole('button', { name: 'I called' }).click();
  await mine(staff).waitFor({ state: 'detached' });
  await inBothLanguages(staff, '/admin/asked-for?status=answered', mine, 'the answers', { shots, name: 'asked-answered' });
  const told = (page, lang) => main(page).locator(`a[href="/${lang}/p/${slug}"]`).filter({ hasText: `${run}` });
  await inBothLanguages(buyer, '/account?show=messages', told, 'the answer', { shots, name: 'asked-message' });
  await buyer.goto(`${BASE}/en/account?show=messages`);
  await told(buyer, 'en').click();
  await buyer.waitForURL(`${BASE}/en/p/${slug}`);
  await shop.goto(`${BASE}/en/seller/${sellerId}/wishes`);
  await main(shop).getByRole('heading', { level: 1 }).waitFor();
  expect(await wish(shop).count() === 0, `shops still read what ${BRAND} has`);
  console.log('4 the buyer is told, and the message leads to the product');

  // 5. Not yet, and then after all.
  const later = randomInt(1e5, 1e6);
  await ask(buyer, 'en', `Weaving loom ${later}`);
  await ask(guest, 'en', `Weaving loom ${later}`, `09${randomInt(1e7, 1e8)}`);
  const second = (page) => main(page).locator('[data-asked] > li').filter({ hasText: `${later}` });
  await staff.goto(`${BASE}/en/admin/asked-for`);
  await second(staff).getByRole('radio', { name: 'Not yet' }).check();
  await second(staff).getByRole('button', { name: 'Send this answer' }).click();
  await second(staff).waitFor({ state: 'detached' });
  // The guest left only a number: called about "not yet".
  const call = async () => {
    await staff.goto(`${BASE}/en/admin/asked-for?status=to_call`);
    await second(staff).getByRole('button', { name: 'Open the number' }).click();
    await second(staff).getByRole('button', { name: 'I called' }).click();
    await second(staff).waitFor({ state: 'detached' });
  };
  await call();
  await inBothLanguages(staff, '/admin/asked-for?status=answered', second, 'an answer that may get better', { shots, name: 'asked-later' });
  await staff.goto(`${BASE}/en/admin/asked-for?status=answered`);
  await second(staff).getByLabel('Address of the product’s page').fill(`${BASE}/en/p/${slug}`);
  await second(staff).getByRole('button', { name: `${BRAND} has it now` }).click();
  await second(staff).getByText('Whoever was signed in and was told').waitFor({ state: 'detached' });
  await second(staff).locator(`a[href="/en/p/${slug}"]`).waitFor();
  await buyer.goto(`${BASE}/en/account?show=messages`);
  const heard = main(buyer).locator('li').filter({ hasText: `${later}` });
  await heard.first().waitFor();
  expect(await heard.count() === 2, `the buyer heard it ${await heard.count()} times`);
  expect(await heard.locator(`a[href="/en/p/${slug}"]`).count() === 1, 'the better answer leads to the product once');
  // They stand under "To call" once more, and it says that they were called before (D-150).
  await inBothLanguages(staff, '/admin/asked-for?status=to_call', second, 'who is to be called again', { shots, name: 'asked-again' });
  await staff.goto(`${BASE}/en/admin/asked-for?status=to_call`);
  const again = await second(staff).innerText();
  expect(again.includes(`${BRAND} has it now`) && again.includes('called about “Not yet” on'), again);
  await call();
  console.log('5 after “not yet” the better answer still comes, once; whoever only left a number is called again, once');

  nothingElseWentWrong(Array.from({ length: refusals }, () => ['staff', 401]));
  console.log('WHO ASKS FOR A PRODUCT GETS AN ANSWER: ALL PASSED');
} finally {
  await browser.close();
}
