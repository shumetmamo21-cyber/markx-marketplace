// The pictures of the phone for the page in Google Play (D-204; docs/google-play/store-page.md): six in
// English and six in Amharic, 1,080 × 1,920 as Google asks for, of what a buyer sees. From the site that
// MARKX_WEB_ORIGIN names; signed in nowhere, so that nothing of anybody stands in them.
//
//   node scripts/store-pictures.mjs FOLDER
import { createRequire } from 'node:module';

import { BASE, expect } from '../e2e/phone.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const folder = process.argv[2];
expect(folder, 'say into which folder');
const browser = await chromium.launch();
try {
  const { results } = await (await fetch(`${BASE}/api/v1/search?q=&lang=en&limit=50`)).json();
  // What several shops sell shows best what the site is for.
  const product = [...results].sort((one, other) => (other.offer_count ?? 0) - (one.offer_count ?? 0))[0];
  const { offers } = await (await fetch(`${BASE}/api/v1/catalog/products/${product.slug}/offers`)).json();
  const pages = ['', '/categories', '/search?q=samsung', `/p/${product.slug}`, `/s/${offers[0].store_slug}`, '/help'];
  for (const lang of ['en', 'am']) {
    const context = await browser.newContext({ viewport: { width: 360, height: 640 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true, locale: lang === 'am' ? 'am-ET' : 'en-GB' });
    const page = await context.newPage();
    for (const [at, path] of pages.entries()) {
      await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
      await page.screenshot({ path: `${folder}/${lang}-${at + 1}.png` });
    }
    await context.close();
  }
  console.log('12 pictures');
} finally {
  await browser.close();
}
