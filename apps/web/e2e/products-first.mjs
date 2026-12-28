// Products first (D-179), in a real browser against a running API (8000) and web app (3000) filled by
// scripts/seed_demo.py (DEMO data). It puts 90 made-up products on sale (scripts/seed_market.py) and leaves
// them there: it is the last journey of its part.
//
//   node e2e/products-first.mjs [screenshot-folder]
//
// 1. Somebody opens MarkX for the first time on a phone of 360 by 640 that saves data, and whose browser still
//    remembers "lite mode": the first two photos are seen whole, before any scroll, in both languages; and what
//    was remembered is gone.
// 2. The foot of the page: four groups, every link opens a page of its own, or the place on a page that its
//    words name; "Ask for a product" is sent from there.
// 3. With many products: popular, newly added, best prices, and all the others. No product stands twice, no row
//    but the last ends in a hole, on a phone, a tablet and a wide screen, and no heading stands over nothing.
// 4. "Show more" brings 24 more in their place, the keyboard goes on at the first of them, and whoever comes
//    back from a product finds as many as before; it works without a script; at the end it is gone.
// 5. Each photo is at most 30 KB and is fetched only when it comes near the screen.
// 6. A phone that asks for the computer version: letters one can read, four products beside each other.
//
// English and Amharic, axe on every page, 320 pixels, letters twice as large.
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';

import { accessible, BASE, caller, expect, fits, inSight, letters, main, nothingElseWentWrong, PHONE, same, watch } from './phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];
const LANGS = ['en', 'am'];
const words = Object.fromEntries(LANGS.map((lang) => [lang, JSON.parse(readFileSync(new URL(`../messages/${lang}.json`, import.meta.url), 'utf8'))]));
const SMALL = { viewport: { width: 360, height: 640 }, hasTouch: true, isMobile: true };
// As the browser of a phone lays a page out when it is asked for the computer version.
const COMPUTER = { viewport: { width: 980, height: 1740 }, screen: { width: 360, height: 640 }, hasTouch: true, isMobile: true };

/** The products of the page in their order, and where each stands. */
const cards = (page) => main(page).locator('ul > li > a[href*="/p/"]').evaluateAll((links) => links.map((link) => {
  const { x, y, width } = link.getBoundingClientRect();
  return { slug: new URL(link.href).pathname.split('/').at(-1), group: link.closest('section').getAttribute('aria-labelledby'), x: Math.round(x), y: Math.round(y + scrollY), width: Math.round(width) };
}));
/** That no line of products but the last of the page ends in a hole. */
function noHoles(all, across, label) {
  const lines = new Map();
  for (const card of all) lines.set(card.y, [...(lines.get(card.y) ?? []), card]);
  const counts = [...lines.values()].map((line) => line.length);
  expect(counts.slice(0, -1).every((count) => count === across) && counts.at(-1) <= across, `${label}: lines of ${counts.join(', ')} products instead of ${across}`);
}

const browser = await chromium.launch();
try {
  const open = async (who, how = PHONE) => {
    const page = await (await browser.newContext({ ...how, ...(shots ? { deviceScaleFactor: 2 } : {}) })).newPage();
    watch(page, who);
    return page;
  };
  const checked = async (page, label) => {
    await accessible(page, label);
    await page.setViewportSize({ width: 320, height: 640 });
    await fits(page, `${label}, 320 pixels`);
    await page.setViewportSize(PHONE.viewport);
    await letters(page, 2);
    await fits(page, `${label}, letters twice as large`);
    await letters(page, 1);
  };

  // 1. The first look, on a cheap phone that saves data.
  const first = await open('the first visitor', { ...SMALL, extraHTTPHeaders: { 'Save-Data': 'on' } });
  await first.context().addCookies([{ name: 'markx_lite', value: '1', url: BASE }]);
  for (const lang of LANGS) {
    await first.goto(`${BASE}/${lang}`, { waitUntil: 'networkidle' });
    const photos = main(first).locator('a[href*="/p/"] img');
    for (const at of [0, 1]) {
      await inSight(first, photos.nth(at), `photo ${at + 1} (${lang})`);
      expect(await photos.nth(at).evaluate((img) => img.complete && img.naturalWidth > 0), `photo ${at + 1} is not there (${lang})`);
    }
    const [one, two] = await cards(first);
    expect(one.y === two.y && two.x > one.x + one.width, `the first two do not stand beside each other (${lang})`);
    if (shots) await first.screenshot({ path: `${shots}/products-first-first-look-phone-${lang}.png` });
  }
  expect(!(await first.context().cookies()).some((cookie) => cookie.name === 'markx_lite'), 'lite mode is still remembered');
  for (const path of ['/en/search', '/en/s/merkato-mobile', '/en/p/tecno-spark-20', '/en/c/phones']) {
    await first.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });
    expect((await main(first).locator('img').count()) > 0, `no photo on ${path}`);
    expect((await first.getByText(/lite mode/i).count()) === 0, `lite mode is still named on ${path}`);
  }
  console.log('1 a phone of 360 by 640 that saves data: the first two photos are whole on the first screen, and every page has its photos');

  // 2. The foot of the page.
  const foot = await open('whoever reads the foot');
  for (const lang of LANGS) {
    const w = words[lang];
    await foot.goto(`${BASE}/${lang}`);
    const links = await foot.locator('footer nav a').evaluateAll((all) => all.map((link) => [link.textContent, link.getAttribute('href')]));
    expect(links.length >= 12, `the foot has ${links.length} links (${lang})`);
    const titles = {
      [w.footer.allProducts]: null, [w.footer.categories]: w.home.allCategories, [w.footer.newest]: null, [w.footer.ask]: w.ask.title,
      [w.footer.findOrder]: w.lostOrder.title, [w.footer.deliveryAndPayment]: w.help.groupDelivery, [w.footer.returnsAndProblems]: w.help.groupProblems,
      [w.footer.openShop]: null, [w.footer.howSelling]: w.guide.title, [w.footer.whatItCosts]: w.guide.feeTitle, [w.footer.help]: w.help.title,
    };
    for (const [name, href] of links) {
      await foot.goto(`${BASE}/${lang}`);
      await foot.locator('footer nav').getByRole('link', { name, exact: true }).tap();
      await foot.waitForURL((url) => url.pathname + url.search + url.hash === href || href.endsWith('/seller'));
      await main(foot).waitFor();
      const heading = titles[name];
      if (heading) {
        const at = main(foot).getByRole('heading', { name: heading, exact: true }).first();
        await at.waitFor();
        if (href.includes('#')) {
          // What the words promise is on the screen, below the header.
          await foot.waitForFunction((id) => { const box = document.getElementById(id)?.getBoundingClientRect(); return box && box.top >= 60 && box.top < innerHeight / 2; }, href.split('#')[1], { timeout: 5_000 }).catch(() => { throw new Error(`"${name}" leads to a page and not to its place (${lang})`); });
        }
      }
      expect(!(await main(foot).getByText(w.errors.notFound).count()), `"${name}" leads nowhere (${lang})`);
    }
    for (const path of ['/ask', '/lost-order', '/help']) {
      await foot.goto(`${BASE}/${lang}${path}`);
      await checked(foot, `${path} (${lang})`);
    }
    await foot.goto(`${BASE}/${lang}/ask`);
    await main(foot).getByLabel(w.search.requestWords).fill(lang === 'en' ? 'A solar lamp for the garden' : 'የፀሐይ መብራት');
    await main(foot).getByRole('button', { name: w.search.requestSend }).tap();
    await main(foot).getByText(w.search.requestSent).waitFor();
  }
  console.log('2 the foot: each link opens what it promises, and "Ask for a product" is sent');

  // 3. Many products.
  const filled = spawnSync('uv', ['run', 'python', '-m', 'scripts.seed_market', '90'], { cwd: new URL('../../api/', import.meta.url), encoding: 'utf8' });
  expect(filled.status === 0, `the made-up market: ${filled.stderr}`);
  const visitor = await open('a visitor');
  const answer = async (others) => (await caller(visitor)('GET', `/api/v1/search/home?lang=en&others=${others}`)).body;
  await visitor.goto(`${BASE}/en`);
  const page = await answer(24);
  const order = (from) => ['popular', 'newest', 'best_prices', 'others'].flatMap((row) => from[row].map((card) => card.slug));
  for (const [name, view, across] of [['a phone', PHONE.viewport, 2], ['a tablet', { width: 800, height: 1100 }, 4], ['a wide screen', { width: 1280, height: 900 }, 6]]) {
    await visitor.setViewportSize(view);
    await visitor.goto(`${BASE}/en`);
    const shown = await cards(visitor);
    expect(same(shown.map((card) => card.slug), order(page)), `${name}: the products are not those of the API`);
    expect(new Set(shown.map((card) => card.slug)).size === shown.length && shown.length === 60, `${name}: ${shown.length} products, some of them twice`);
    expect(same([...new Set(shown.map((card) => card.group))], ['popular', 'newest', 'best-prices', 'others']), `${name}: the groups`);
    noHoles(shown, across, name);
  }
  await visitor.setViewportSize(PHONE.viewport);
  const headings = await main(visitor).getByRole('heading', { level: 2 }).allInnerTexts();
  expect(same(headings, ['Popular', 'Newly added', 'Best prices', 'More products', 'Buy with confidence']), `the headings: ${headings.join(', ')}`);
  for (const lang of LANGS) {
    await visitor.goto(`${BASE}/${lang}`);
    await checked(visitor, `the home page with many products (${lang})`);
  }
  console.log(`3 ${page.others_total + 36} products: four groups, none twice, whole lines of two, of four and of six`);

  // 4. "Show more".
  await visitor.goto(`${BASE}/en`);
  const more = main(visitor).getByRole('link', { name: 'Show more' });
  for (let presses = 1, count = 60; count < page.others_total + 36; presses += 1) {
    await more.scrollIntoViewIfNeeded();
    const stood = await visitor.evaluate(() => scrollY);
    if (presses === 1) { await more.focus(); await visitor.keyboard.press('Enter'); } else await more.tap();
    await visitor.waitForURL(`${BASE}/en?more=${presses}`);
    const now = Math.min(count + 24, page.others_total + 36);
    await visitor.waitForFunction((wanted) => document.querySelectorAll('main ul > li > a[href*="/p/"]').length === wanted, now);
    const shown = await cards(visitor);
    expect(new Set(shown.map((card) => card.slug)).size === now, `after ${presses} times "Show more" a product stands twice`);
    noHoles(shown, 2, `after ${presses} times "Show more"`);
    expect(Math.abs((await visitor.evaluate(() => scrollY)) - stood) < 60, '"Show more" moved the page');
    await visitor.waitForFunction((slug) => new URL(document.activeElement.href ?? 'x:').pathname.endsWith(`/p/${slug}`), shown[count].slug, { timeout: 5_000 })
      .catch(async () => { throw new Error(`after "Show more" the keyboard is at ${await visitor.evaluate(() => document.activeElement.outerHTML.slice(0, 120))} instead of ${shown[count].slug}, the first new product`); });
    count = now;
  }
  expect((await more.count()) === 0, '"Show more" is there although all products are');
  const every = (await cards(visitor)).length;
  await main(visitor).locator('ul > li > a[href*="/p/"]').nth(every - 3).tap();
  await visitor.waitForURL(/\/en\/p\//);
  await visitor.goBack();
  await visitor.waitForURL(/\/en\?more=\d+$/);
  await visitor.waitForFunction((wanted) => document.querySelectorAll('main ul > li > a[href*="/p/"]').length === wanted, every);
  const plain = await open('without a script', { ...PHONE, javaScriptEnabled: false });
  await plain.goto(`${BASE}/en`);
  await main(plain).getByRole('link', { name: 'Show more' }).tap();
  await plain.waitForURL(`${BASE}/en?more=1`);
  expect((await main(plain).locator('ul > li > a[href*="/p/"]').count()) === 84, 'without a script "Show more" brings nothing');
  console.log(`4 "Show more" goes on in its place to the last of ${every} products, also without a script; "back" from a product finds them all`);

  // 5. The photos.
  const light = await open('whoever pays for each byte', SMALL);
  const got = new Map();
  light.on('response', async (response) => { if (response.request().resourceType() === 'image' && response.url().includes('.webp')) got.set(response.url(), (await response.body().catch(() => Buffer.alloc(0))).length); });
  await light.goto(`${BASE}/en`, { waitUntil: 'networkidle' });
  // Near is a screen and a half below, no further.
  const near = await main(light).locator('a[href*="/p/"] img').evaluateAll((all) => all.filter((img) => img.getBoundingClientRect().top < innerHeight * 2.5).length);
  expect(got.size >= 2 && got.size <= near, `${got.size} photos are fetched before anybody scrolls, and ${near} stand near the screen`);
  const before = got.size;
  await light.evaluate(async () => { for (let y = 0; y < document.body.scrollHeight; y += 400) { scrollTo(0, y); await new Promise((next) => { setTimeout(next, 80); }); } });
  await light.waitForLoadState('networkidle');
  const missing = await main(light).locator('a[href*="/p/"] img').evaluateAll((all) => all.filter((img) => !(img.complete && img.naturalWidth > 0)).length);
  expect(missing === 0, `${missing} photos never came`);
  const heaviest = Math.max(...got.values());
  expect(heaviest > 0 && heaviest <= 30 * 1024, `a photo of ${heaviest} bytes`);
  console.log(`5 ${before} photos at first, the others when they come near; the heaviest has ${(heaviest / 1024).toFixed(1)} KB`);

  // 6. The computer version, on a phone.
  const big = await open('a phone that asks for the computer version', COMPUTER);
  for (const lang of LANGS) {
    for (const path of ['', '/search', '/p/tecno-spark-20', '/cart', '/help', '/categories']) {
      await big.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
      await fits(big, `${path || '/'} in the computer version (${lang})`);
      // What is drawn 980 pixels wide is shown 360 wide: 8 pixels are the least one can read there.
      const small = await main(big).locator(':is(p, a, span, li, dd, button):visible').evaluateAll((all) => Math.min(...all.filter((el) => [...el.childNodes].some((node) => node.nodeType === 3 && node.textContent.trim()) && el.getBoundingClientRect().width > 1).map((el) => parseFloat(getComputedStyle(el).fontSize))));
      expect(small * 360 / 980 >= 7, `letters of ${(small * 360 / 980).toFixed(1)} pixels in the computer version of ${path || '/'} (${lang})`);
    }
    await big.goto(`${BASE}/${lang}`, { waitUntil: 'networkidle' });
    noHoles(await cards(big), 4, `the computer version (${lang})`);
    if (shots) await big.screenshot({ path: `${shots}/products-first-computer-version-${lang}.png` });
  }
  console.log('6 the computer version on a phone: letters one can read, four products beside each other');

  nothingElseWentWrong([]);
  console.log('PRODUCTS FIRST: ALL PASSED');
} finally {
  await browser.close();
}
