// What a chat reads when somebody sends a link (D-141), against a running API (8000)
// and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   node e2e/link-card.mjs [screenshot-folder]
//
// The pages are read as a chat reads them: once, without a browser, a cookie or a
// script. Then the icon and the cards are looked at in a browser.
import { createRequire } from 'node:module';

import { BASE, expect } from './phone.mjs';
import { BRAND } from './name.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const shots = process.argv[2];

/** The head of a page, as a chat sees it. */
const read = async (path, agent = 'TelegramBot (like TwitterBot)') => {
  const answer = await fetch(`${BASE}${path}`, { headers: { 'user-agent': agent } });
  const html = await answer.text();
  const tags = Object.fromEntries([...html.matchAll(/<meta [^>]*(?:property|name)="([^"]+)"[^>]*content="([^"]*)"/g)].map(([, name, content]) => [name, content.replaceAll('&amp;', '&')]));
  return { answer, html, tags };
};
const picture = async (url) => {
  const answer = await fetch(url);
  expect(answer.ok, `${url}: ${answer.status}`);
  return { type: answer.headers.get('content-type'), size: (await answer.arrayBuffer()).byteLength };
};

const pages = await (await fetch(`${BASE}/api/v1/catalog/public-pages`)).json();
const [product] = pages.products;
const [store] = pages.stores;

// 1. A product and a shop, in the language of the link; a photo a chat can read.
for (const lang of ['en', 'am']) {
  const { tags, answer, html } = await read(`/${lang}/p/${product}`);
  expect(tags['og:title'] && tags['og:title'] !== `${BRAND}`, `no name: ${JSON.stringify(tags)}`);
  expect(tags['og:image'].startsWith(`${BASE}/api/v1/cards/products/${product}.jpg`), tags['og:image']);
  expect(tags['og:locale'] === (lang === 'am' ? 'am_ET' : 'en_US'), tags['og:locale']);
  expect(!/ETB|ብር/.test(Object.entries(tags).filter(([name]) => /^(og|twitter):/.test(name)).join()), 'a price stands on the card');
  const drawn = await picture(tags['og:image']);
  expect(drawn.type === 'image/jpeg' && drawn.size < 300_000, JSON.stringify(drawn));
  expect(answer.headers.get('x-robots-tag') === 'noindex, nofollow', 'search engines are not asked to stay away');
  const facts = JSON.parse(html.match(/<script type="application\/ld\+json">(.*?)<\/script>/s)[1]);
  expect(facts['@type'] === 'Product' && facts.image.length && facts.name === tags['og:title'], JSON.stringify(facts));
  const shop = (await read(`/${lang}/s/${store}`)).tags;
  expect(shop['og:title'] && shop['og:image'] && shop['og:url'] === `${BASE}/${lang}/s/${store}`, JSON.stringify(shop));
}
// The prices a search engine reads stand on the page: of the version it shows, not of all.
for (const slug of pages.products.slice(0, 12)) {
  const { html } = await read(`/en/p/${slug}`);
  const script = html.match(/<script type="application\/ld\+json">(.*?)<\/script>/s);
  const { offers } = script ? JSON.parse(script[1]) : {};
  const seen = html.replace(/<script.*?<\/script>/gs, '');
  for (const price of offers ? [offers.lowPrice, offers.highPrice] : []) expect(seen.includes(`ETB ${Number(price).toLocaleString('en-US')}`), `${slug}: ${price} is not on the page`);
}
console.log('1 a product and a shop show their name and picture, in both languages, and no price');

// 2. Every other public page: MarkX's own picture.
for (const path of ['/en', '/am', '/en/help', '/am/categories', '/en/banned-items']) {
  const { tags } = await read(path);
  expect(tags['og:image'] === `${BASE}/card.png`, `${path}: ${tags['og:image']}`);
}
expect((await picture(`${BASE}/card.png`)).type === 'image/png', `${BRAND}'s own picture`);
console.log(`2 every other public page shows ${BRAND}'s own picture`);

// 3. What is nobody's business says MarkX, and a product that is not there has no photo.
const own = (await read('/en')).tags;
const nobody = '00000000-0000-4000-8000-000000000000';
for (const path of [`/en/orders/${nobody}`, `/en/track/${nobody}?expires=1&signature=${'a'.repeat(43)}`, '/am/account', '/en/invitation', `/en/seller/${nobody}/team`, `/am/seller/${nobody}`, '/en/admin/orders', '/en/admin/sign-in', '/en/checkout']) {
  const { tags, answer } = await read(path);
  // An address with nothing behind it has the "not found" page, which is the site's own.
  if (answer.status === 404) expect(tags['og:title'] === own['og:title'] && tags['og:image'] === own['og:image'], `${path}: ${JSON.stringify(tags)}`);
  else expect(tags['og:title'] === `${BRAND}` && !tags['og:image'] && !tags['og:description'], `${path}: ${JSON.stringify(tags)}`);
}
const gone = await read('/en/p/no-such-product-at-all');
expect(gone.answer.status === 404 && !/cards\/products/.test(gone.html), 'a product that is not there has a photo');
expect((await fetch(`${BASE}/api/v1/cards/products/no-such-product-at-all.jpg`)).status === 404, 'a card of nothing');
console.log(`3 a link to an order, an account, an invitation, a team or the staff says only ${BRAND}`);

// 4. The lists for search engines, the icon and the home screen.
const robots = await (await fetch(`${BASE}/robots.txt`)).text();
expect(/Allow: \//.test(robots) && !/Disallow/.test(robots) && !/Sitemap/.test(robots), robots);
const map = await (await fetch(`${BASE}/sitemap.xml`)).text();
for (const lang of ['en', 'am']) expect(map.includes(`<loc>${BASE}/${lang}/p/${product}</loc>`), 'the list of pages lacks a product');
expect(!/\/(orders|account|seller|admin|track)\b/.test(map), 'the list of pages names one that is not public');
const manifest = await (await fetch(`${BASE}/manifest.webmanifest`)).json();
expect(manifest.display === 'standalone' && manifest.scope === '/' && manifest.icons.length === 3, JSON.stringify(manifest));
for (const { src } of manifest.icons) expect((await picture(`${BASE}${src}`)).type === 'image/png', src);
const { html } = await read('/en');
const icons = [...html.matchAll(/<link rel="(?:icon|apple-touch-icon)" href="([^"]+)"/g)].map(([, href]) => href);
expect(icons.length === 1, `icons: ${icons}`);
// The two that a browser and a phone ask for by themselves.
for (const href of [...icons, '/favicon.ico', '/apple-touch-icon.png']) await picture(new URL(href.replaceAll('&amp;', '&'), BASE).href);
console.log('4 the icon, the home screen, and the lists for search engines are there');

// 5. As they look: drawn beside each other the way a chat shows them.
if (shots) {
  const browser = await chromium.launch();
  try {
    const page = await (await browser.newContext({ deviceScaleFactor: 2 })).newPage();
    for (const [lang, place] of [['en', 'phone'], ['am', 'phone'], ['en', 'desktop'], ['am', 'desktop']]) {
      const cards = [];
      for (const path of [`/${lang}/p/${product}`, `/${lang}/s/${store}`, `/${lang}/help`, `/${lang}/orders/${nobody}`]) cards.push({ path, ...(await read(path)).tags });
      await page.setViewportSize(place === 'phone' ? { width: 360, height: 800 } : { width: 1000, height: 640 });
      await page.goto(`${BASE}/${lang}/help`);
      await page.evaluate(({ cards, columns }) => {
        document.head.querySelectorAll('style, link[rel="stylesheet"]').forEach((one) => one.remove());
        document.body.innerHTML = `<div style="display:grid;grid-template-columns:repeat(${columns},1fr);gap:12px;padding:12px;background:#dfe7e2;font:15px/1.35 system-ui,'Noto Sans Ethiopic',sans-serif;box-sizing:border-box;min-height:100vh;align-content:start"></div>`;
        const list = document.body.firstElementChild;
        for (const card of cards) {
          const box = list.appendChild(Object.assign(document.createElement('div'), { style: 'background:#fff;border-radius:12px;padding:10px;overflow:hidden' }));
          const line = (text, style) => box.appendChild(Object.assign(document.createElement('div'), { textContent: text, style }));
          line(new URL(card.path, location.href).href.slice(0, 60), 'color:#11694e;font-size:12px;word-break:break-all');
          line(card['og:site_name'] ?? '', 'color:#4f5f57;font-size:12px;margin-top:6px');
          line(card['og:title'], 'font-weight:700');
          if (card['og:description']) line(card['og:description'].slice(0, 110), 'color:#4f5f57;font-size:13px');
          if (card['og:image']) box.appendChild(Object.assign(document.createElement('img'), { src: card['og:image'], style: 'width:100%;border-radius:8px;margin-top:8px;display:block;outline:1px solid #d3e3da' }));
        }
      }, { cards, columns: place === 'phone' ? 1 : 2 });
      await page.waitForFunction(() => [...document.images].every((image) => image.complete && image.naturalWidth));
      await page.screenshot({ path: `${shots}/link-card-${place}-${lang}.png`, fullPage: true });
    }
  } finally {
    await browser.close();
  }
}
console.log('WHAT A LINK SHOWS: ALL PASSED');
