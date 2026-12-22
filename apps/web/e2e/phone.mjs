// What the two journeys of D-124 share: somebody with a 360-pixel phone and a
// touch screen, against a running API (8000) and web app (3000) filled by
// scripts/seed_demo.py (DEMO data), and what they can see, hear and do.
import { checkAccessibility } from './a11y.mjs';

export const BASE = process.env.MARKX_WEB_ORIGIN || 'http://localhost:3000';
export const PHONE = { viewport: { width: 360, height: 800 }, hasTouch: true, isMobile: true };
export const SHOPS = { 'merkato-mobile': '0911000901', 'bole-phone-house': '0911000902', 'piassa-electronics': '0911000903' };
export const menu = `${BASE}/en/account?show=menu`;

export function expect(condition, message) {
  if (!condition) throw new Error(message);
}
export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
export const birr = (santim) => `ETB ${(santim / 100).toLocaleString('en', { minimumFractionDigits: santim % 100 ? 2 : 0 })}`;
export const main = (page) => page.getByRole('main');
export const until = async (page, ready, arg, message) => page.waitForFunction(ready, arg, { timeout: 10_000 }).catch(() => { throw new Error(message); });

/** Calls the API as the page does, with the page's own session. */
export function caller(page) {
  return (method, path, body) => page.evaluate(async ([m, p, b]) => {
    const csrf = decodeURIComponent((document.cookie.split('; ').find((c) => c.startsWith('markx_csrf=')) || '=').split('=')[1]);
    const r = await fetch(p, { method: m, cache: 'no-store', headers: { 'Content-Type': 'application/json', 'X-MarkX-Client': 'web', 'X-CSRF-Token': csrf }, body: b ? JSON.stringify(b) : undefined });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, path, body]);
}

const texted = async (call, phone) => (await call('GET', `/api/v1/dev/sms-inbox?phone=${phone}`)).body.at(-1).text.match(/\b\d{6}\b/)[0];

/** On the sign-in page, as a person does it: the number, the code, the button. */
export async function signIn(page, phone) {
  await page.fill('input[type=tel]', phone);
  await page.getByRole('button', { name: 'Send code' }).tap();
  await page.getByText('We sent a code').waitFor();
  await page.fill('input[name=code]', await texted(caller(page), phone));
  await page.getByRole('button', { name: 'Sign in', exact: true }).tap();
}

const errors = [];
let cut = false; // the journey itself has taken the connection away
export const connection = {
  drop() { cut = true; },
  back() { cut = false; },
};
/** Notes what goes wrong on a page. */
export function watch(page, who) {
  page.on('console', (m) => {
    if (cut && /ERR_CONNECTION_FAILED/.test(m.text())) return;
    if (m.type() === 'error' && !/_rsc=|404 \(Not Found\)/.test(m.text())) errors.push(`${who}: ${m.text().slice(0, 160)}`);
  });
  page.on('pageerror', (error) => errors.push(`${who}: ${String(error).slice(0, 160)}`));
}
/** Nothing has gone wrong but the refusals the journey asked for, which the
 * browser notes too: each of `asked` (who, and the status) once. */
export function nothingElseWentWrong(asked) {
  for (const [who, status] of asked) {
    const at = errors.findIndex((line) => line.startsWith(`${who}: `) && line.includes(`status of ${status}`));
    if (at >= 0) errors.splice(at, 1);
  }
  expect(errors.length === 0, `errors in the browser:\n  ${errors.join('\n  ')}`);
}

/** The accessibility check, once the page has its title. Next.js makes that
 * anew each time a page is read again, and for a third of a second there may
 * be none. Axe does not see a page that is wider than the screen. */
export async function accessible(page, label) {
  await until(page, () => document.title !== '', null, `${label}: the page has no title`);
  await checkAccessibility(page, label);
  await fits(page, label);
}

// By the width the page has to stand in: `window.innerWidth` grows with a page
// that is too wide for a phone, so that nothing would ever be.
export async function fits(page, label) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide <= 0, `${label}: ${wide}px wider than the screen`);
}

/** Letters `times` as large as the site's own, as set on the phone. */
export const letters = async (page, times) => (await page.context().newCDPSession(page)).send('Page.setFontSizes', { fontSizes: { standard: 16 * times, fixed: 13 * times } });

/** Two quick taps of a finger at one place, by someone who is not sure of the
 * first. The page is not scrolled for them: what is tapped must be in sight. */
export async function tapTwice(page, button) {
  await button.tap({ trial: true }); // in view, and no action is still settling
  const { x, y, width, height } = await button.boundingBox();
  const at = [x + width / 2, y + height / 2];
  await page.touchscreen.tap(...at);
  await page.waitForTimeout(250);
  await page.touchscreen.tap(...at);
}

/** That something stands on the first screen, above the bar at its bottom. */
export async function inSight(page, part, label) {
  await part.waitFor();
  const { y, height } = await part.boundingBox();
  const { y: end } = await page.locator('.bottom-bar').boundingBox();
  expect(y >= 0 && y + height <= end, `${label} is not on the first screen: it ends at ${Math.round(y + height)} px, the bar begins at ${Math.round(end)}`);
}

/** That what has just been said has the place of the keyboard, so that a
 * screen reader reads it: that line itself, not the whole page around it. */
export const readOut = (page, words, label) => until(page, (said) => {
  const at = document.activeElement;
  return at?.getAttribute('role') === 'status' && at.textContent.includes(said);
}, words, `${label}: nobody who listens is told "${words}"`);

/** How many milliseconds pass on a page from one moment to another; each is a
 * function that says whether it has come. */
export const between = (page, from, to) => page.evaluate(`(async () => {
  const moment = async (come) => {
    for (const end = performance.now() + 15_000; !come(); await new Promise((go) => setTimeout(go, 20))) if (performance.now() > end) return NaN;
    return performance.now();
  };
  const began = await moment(${from});
  return Math.round(await moment(${to}) - began);
})()`);

/** Something the demo shops sell from their shelves and bring with their own
 * rider, which somebody new may order one of: every such offer of one shop on
 * one product, for whom `enough` says so. */
export async function findOffers(call, enough) {
  for (const { slug } of (await call('GET', '/api/v1/search?q=&lang=en&limit=50')).body.results) {
    const { offers } = (await call('GET', `/api/v1/catalog/products/${slug}/offers`)).body;
    for (const store of Object.keys(SHOPS)) {
      const own = offers.filter((offer) => offer.store_slug === store && offer.in_stock && !offer.digital_delivery && offer.made_to_order_days === null && offer.delivers_by_seller_rider);
      const found = own.length ? enough(own) : null;
      if (found) return { slug, store, offers: found };
    }
  }
  throw new Error('no demo shop sells what this journey needs');
}
