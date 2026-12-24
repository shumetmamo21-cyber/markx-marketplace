// A photo that was taken down is gone for everybody (D-137), against a running API
// (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/taken-down.mjs [screenshot-folder]
//
// 1. A shop lists something with two photos and takes one down: its exact address
//    answers "not found" after the worker's next pass.
// 2. Staff take the listing down: no photo of it has an address any more. The shop
//    and the staff still see them, on their own pages, through links of their own
//    that open for nobody else.
// 3. Staff lift it: the same addresses answer again.
// 4. Staff suspend the shop (D-145): its photos and its own picture have no address any
//    more, and the shop still sees both on its own pages; when staff reinstate it, the
//    same addresses answer again.
//
// English and Amharic, a phone's and a desktop's screen, axe. The listing is ended
// at the end.
import { spawnSync } from 'node:child_process';
import { randomInt } from 'node:crypto';
import { createRequire } from 'node:module';

import { BASE, caller, expect, inBothLanguages, main, nothingElseWentWrong, PHONE, SHOPS, signIn, signInStaff, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const TOTP = process.env.MARKX_DEMO_TOTP_SECRET;
expect(TOTP, 'set MARKX_DEMO_TOTP_SECRET to the demo staff secret the seed printed');
const worker = () => {
  const done = spawnSync('uv', ['run', 'python', '-m', 'markx.worker', '--once'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(done.status === 0, `a pass of the worker: ${done.stderr.slice(-600)}`);
};

const browser = await chromium.launch();
try {
  const signedIn = async (who, phone) => {
    const page = await (await browser.newContext({ ...PHONE, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
    watch(page, who);
    await page.goto(`${BASE}/en/sign-in?next=/en/cart`);
    await signIn(page, phone);
    await page.waitForURL(`${BASE}/en/cart`);
    return page;
  };
  const done = async (answer, what) => {
    const { status, body } = await answer;
    expect(status >= 200 && status < 300, `${what}: ${status} ${JSON.stringify(body)}`);
    return body;
  };
  const answers = async (urls) => Promise.all(urls.map(async (url) => (await fetch(new URL(url, BASE))).status));

  // 1. Two photos, drawn here; one is taken down.
  const shop = await signedIn('the shop', SHOPS['bole-phone-house']);
  const asShop = caller(shop);
  const sellerId = (await asShop('GET', '/api/v1/me')).body.sellers.find((one) => one.store_slug === 'bole-phone-house').seller_id;
  const made = await shop.evaluate(async ([id, run]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const categories = await (await fetch('/api/v1/catalog/categories?lang=en')).json();
    const all = (list) => list.flatMap((one) => [one, ...all(one.children ?? [])]);
    const draw = (colour) => new Promise((go) => {
      const canvas = Object.assign(document.createElement('canvas'), { width: 480, height: 360 });
      const pen = canvas.getContext('2d');
      pen.fillStyle = '#ffffff'; pen.fillRect(0, 0, 480, 360);
      pen.fillStyle = colour; pen.beginPath(); pen.ellipse(240, 200, 150, 90, 0, 0, 7); pen.fill();
      canvas.toBlob(go, 'image/png');
    });
    const form = new FormData();
    form.append('listing', JSON.stringify({ category_id: all(categories).at(-1).id, title_en: `Clay bowl ${run} (DEMO)`, description_en: 'A made-up bowl for the demo.', condition: 'new', handmade: true, price_santim: 45000, quantity: 2, delivers_by_seller_rider: true, offers_shop_collection: true, accepts_banned_list: true }));
    for (const colour of ['#8a4b2a', '#2f6d8a']) form.append('photos', new File([await draw(colour)], 'bowl.png', { type: 'image/png' }));
    const r = await fetch(`/api/v1/seller/${id}/listings`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [sellerId, `${randomInt(1e5, 1e6)}`]);
  const listing = await done(Promise.resolve(made), 'the listing');
  worker();
  const own = `/api/v1/seller/${sellerId}/listings/${listing.product_id}`;
  const photos = (await done(asShop('GET', `${own}?lang=en`), 'the listing')).photos;
  const addresses = photos.flatMap((photo) => [photo.thumb_url, photo.main_url]);
  expect((await answers(addresses)).join() === '200,200,200,200', 'the photos are not there');
  await done(asShop('POST', `${own}/photos/${photos[1].id}/remove`), 'taking a photo down');
  worker();
  expect((await answers(addresses)).join() === '200,200,404,404', `after the shop took one down: ${await answers(addresses)}`);
  console.log('1 a photo that its shop took down has no address any more; the other one has');

  // 2. Staff take the listing down.
  const staff = await (await browser.newContext({ viewport: { width: 1280, height: 900 }, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
  watch(staff, 'staff');
  const refusals = await signInStaff(staff, TOTP);
  await done(caller(staff)('POST', `/api/v1/admin/offers/${listing.offer_id}/remove`, { reason: 'Demo: a photo of somebody else.' }), 'the takedown');
  worker();
  expect((await answers(addresses)).join() === '404,404,404,404', `after the takedown: ${await answers(addresses)}`);
  const drawn = (page) => main(page).locator('img[src*="/taken-down-pictures/"]');
  const seen = async (page) => expect(await drawn(page).first().evaluate((image) => image.complete && image.naturalWidth) > 0, 'the photo is not drawn');
  await inBothLanguages(shop, `/seller/${sellerId}/listings/${listing.product_id}`, drawn, 'the shop sees its photo', { shots, name: 'taken-down-shop' });
  await seen(shop);
  await inBothLanguages(staff, '/admin/listings', drawn, 'staff see it', { shots, name: 'taken-down-staff' });
  await seen(staff);
  const links = [await drawn(shop).first().getAttribute('src'), await drawn(staff).first().getAttribute('src')];
  const asAnother = await signedIn('another shop', SHOPS['piassa-electronics']);
  const refused = await asAnother.evaluate(async (urls) => Promise.all(urls.map(async (url) => (await fetch(url)).status)), links);
  expect(refused.join() === '403,403' && (await answers(links)).join() === '401,401', `their links open for others: ${refused}, ${await answers(links)}`);
  console.log('2 no photo of a listing that staff took down has an address; its shop and the staff still see them, and nobody with their links does');

  // 3. Lifted.
  await done(caller(staff)('POST', `/api/v1/admin/offers/${listing.offer_id}/restore`, { reason: 'Demo: it is their own.' }), 'lifting it');
  worker();
  expect((await answers(addresses)).join() === '200,200,404,404', `after it was lifted: ${await answers(addresses)}`);
  console.log('3 when staff lift it, the same addresses answer again; the one the shop took down stays away');

  // 4. The shop is suspended, and reinstated.
  const logo = await shop.evaluate(async (id) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const canvas = Object.assign(document.createElement('canvas'), { width: 200, height: 200 });
    const pen = canvas.getContext('2d');
    pen.fillStyle = '#0b6b3a'; pen.fillRect(0, 0, 200, 200);
    pen.fillStyle = '#ffffff'; pen.font = 'bold 90px sans-serif'; pen.fillText('BP', 35, 130);
    const form = new FormData();
    form.append('file', new File([await new Promise((go) => canvas.toBlob(go, 'image/png'))], 'logo.png', { type: 'image/png' }));
    const r = await fetch(`/api/v1/seller/${id}/store/logo`, { method: 'POST', body: form, headers: { 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf } });
    return (await r.json()).logo_url;
  }, sellerId);
  const all = [...addresses.slice(0, 2), logo];
  expect((await answers(all)).join() === '200,200,200', `before: ${await answers(all)}`);
  await done(caller(staff)('POST', `/api/v1/admin/sellers/${sellerId}/suspend`, { reason: 'Demo: being looked at.' }), 'suspending the shop');
  worker();
  expect((await answers(all)).join() === '404,404,404', `while it is suspended: ${await answers(all)}`);
  await inBothLanguages(shop, `/seller/${sellerId}/listings/${listing.product_id}`, drawn, 'the suspended shop sees its photo', { shots, name: 'suspended-shop-listing' });
  await seen(shop);
  const ownLogo = (page) => main(page).locator('img[src*="/store/logo"]');
  await inBothLanguages(shop, `/seller/${sellerId}/store`, ownLogo, 'the suspended shop sees its picture', { shots, name: 'suspended-shop-picture' });
  expect(await ownLogo(shop).evaluate((image) => image.complete && image.naturalWidth) > 0, 'the picture is not drawn');
  const kept = await ownLogo(shop).getAttribute('src');
  expect((await answers([kept])).join() === '401' && (await asAnother.evaluate(async (url) => (await fetch(url)).status, kept)) === 404, 'the picture opens for others');
  await done(caller(staff)('POST', `/api/v1/admin/sellers/${sellerId}/reinstate`, { reason: 'Demo: all is well.' }), 'reinstating the shop');
  worker();
  expect((await answers(all)).join() === '200,200,200', `after it was reinstated: ${await answers(all)}`);
  await done(asShop('DELETE', `/api/v1/seller/${sellerId}/store/logo`), 'taking the picture off');
  await done(asShop('POST', `${own}/end`), 'ending the listing');
  console.log('4 while the shop is suspended its photos and its picture have no address; it still sees them itself, and they come back with it');

  nothingElseWentWrong([...Array.from({ length: refusals }, () => ['staff', 401]), ['another shop', 403], ['another shop', 403]]);
  console.log('WHAT WAS TAKEN DOWN: ALL PASSED');
} finally {
  await browser.close();
}
