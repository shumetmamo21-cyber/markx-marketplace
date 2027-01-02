// What the two journeys of D-124 share: somebody with a 360-pixel phone and a
// touch screen, against a running API (8000) and web app (3000) filled by
// scripts/seed_demo.py (DEMO data), and what they can see, hear and do.

import { checkAccessibility } from './a11y.mjs';
import { totp, unusedCode } from './staff-code.mjs';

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

/** The token of an invitation to a team: what stands after the "#" of its
 * link, which must be this site's own page. */
export function teamToken(link) {
  const found = /^(https?:\/\/[^/?#]+)\/(?:am|en)\/invitation#([0-9a-f]{64})$/.exec(link);
  expect(found?.[1] === BASE, `an invitation link that is not this site's: ${link}`);
  return found[2];
}

/** Whoever makes an invitation link gives a name when their account has none:
 * the person they invite sees who invites them (D-127). */
export async function nameTheInviter(part, name = 'Almaz Kebede (DEMO)') {
  const field = part.getByLabel('Your name, as the person you invite sees it');
  if (await field.count()) await field.fill(name);
}

/** The only way into a shop's team (F-37, D-127): a link of `owner`'s, the
 * acceptance of `person` with their own account, and `owner`'s confirmation.
 * By the API, for a journey about something else; `team-invitation.mjs` goes
 * through the pages. Both are callers of the API, signed in. */
export async function joinTeam(owner, sellerId, person, role = 'manager') {
  const links = `/api/v1/seller/${sellerId}/invitations`;
  const made = await owner('POST', `${links}?lang=en`, { role, name: 'Almaz Kebede (DEMO)' });
  expect(made.status === 201, `an invitation link: ${made.status} ${JSON.stringify(made.body)}`);
  const accepted = await person('POST', '/api/v1/me/team-invitation/accept', { token: teamToken(made.body.link), name: 'Tesfa Alemu (DEMO)' });
  expect(accepted.status === 200, `accepting it: ${accepted.status} ${JSON.stringify(accepted.body)}`);
  const confirmed = await owner('POST', `${links}/${made.body.invitation.id}/confirm`);
  expect(confirmed.status === 200, `confirming it: ${confirmed.status} ${JSON.stringify(confirmed.body)}`);
  return confirmed.body;
}

export { totp };

const errors = [];
let cut = false; // the journey itself has taken the connection away
export const connection = {
  drop() { cut = true; },
  back() { cut = false; },
};
/** For a journey that holds a request back or breaks it off, or that plays another phone: in WebKit and
 * Firefox the requests of a page that the phone's own program (D-203) looks after pass through it, past
 * whatever would hold them and without the played phone's name. So there the phone has no such program;
 * the main journeys have it in every engine, and `on-the-phone.mjs` is its own. */
export const NOTHING_BETWEEN = ['webkit', 'firefox'].includes(process.env.MARKX_BROWSER) ? { serviceWorkers: 'block' } : {};
/** WebKit writes this about a question to MarkX's own address that is cut off because
 * the person has gone to the next page: there is no other reason for it there. */
const cutOff = (text) => process.env.MARKX_BROWSER === 'webkit' && text.includes(new URL(BASE).host)
  && /Fetch API cannot load \S+ ?\S* due to access control checks\.$/.test(text);
/** After something was sent, a page reads itself again in the background. A journey that goes
 * to another address meanwhile cuts that off, and WebKit writes "Load failed" on the page that
 * is just being left, without saying what of: so a journey lets that reading end first, for
 * ten seconds at the most. Nobody but a journey leaves within the same tenth of a second. */
function endsReadingFirst(page) {
  const reading = new Set();
  page.on('request', (request) => { if (request.headers().rsc) reading.add(request); });
  for (const over of ['requestfinished', 'requestfailed']) page.on(over, (request) => reading.delete(request));
  for (const way of ['goto', 'reload']) {
    const leave = page[way].bind(page);
    page[way] = async (...where) => {
      for (const end = Date.now() + 10_000; reading.size && Date.now() < end;) await new Promise((go) => setTimeout(go, 50));
      reading.clear();
      return leave(...where);
    };
  }
}
/** Notes what goes wrong on a page. */
export function watch(page, who) {
  endsReadingFirst(page);
  page.on('console', (m) => {
    if (cutOff(m.text())) return;
    // Whatever the network says while there is none; what the site itself says still counts.
    if (cut && /net::ERR_/.test(m.text())) return;
    if (m.type() === 'error' && !/_rsc=|404 \(Not Found\)/.test(m.text())) errors.push(`${who}: ${m.text().slice(0, 160)}`);
  });
  page.on('pageerror', (error) => { if (!cutOff(String(error))) errors.push(`${who}: ${String(error).slice(0, 160)}`); });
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

/** How many, as somebody types it in the cart or on the page of a product (D-215). */
export async function types(part, quantity) {
  const field = part.locator('[data-quantity] input').first();
  await field.fill(String(quantity));
  await field.press('Enter');
}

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

/** The words stand at the field, and the page is there (D-211). */
export const atField = async (field, words) => {
  const said = () => field.evaluate((one) => [document.activeElement === one, (one.getAttribute('aria-describedby') ?? '').split(' ').map((id) => document.getElementById(id)?.textContent ?? '').join(' ')]);
  for (let n = 0; n < 50; n += 1) {
    const [here, now] = await said();
    if (here && now.includes(words)) return;
    await field.page().waitForTimeout(100);
  }
  throw new Error(`at the field stands ${JSON.stringify(await said())}, and not "${words}"`);
};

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
    const { offers } = (await call('GET', `/api/v1/catalog/products/${slug}/offers?zone=bole`)).body;
    for (const store of Object.keys(SHOPS)) {
      const own = offers.filter((offer) => offer.store_slug === store && offer.in_stock && !offer.digital_delivery && offer.made_to_order_days === null && offer.delivery_method === 'seller_rider');
      const found = own.length ? enough(own) : null;
      if (found) return { slug, store, offers: found };
    }
  }
  throw new Error('no demo shop sells what this journey needs');
}

/** The demo administrator, signed in to the staff area on a desktop screen. A
 * code opens one session: one that no journey has used yet (`unusedCode`).
 * Returns how many were refused. */
/** `by`: the page they came for, which asks them to sign in first (D-150). */
export async function signInStaff(page, secret, by = '/en/admin/sign-in') {
  await page.goto(`${BASE}${by}`);
  await page.waitForURL(/\/en\/admin\/sign-in/);
  await page.fill('input[name=phone]', '0911000900');
  await page.fill('input[name=password]', process.env.MARKX_DEMO_STAFF_PASSWORD || 'demo-only-staff-password-1');
  for (let refusals = 0; ; refusals += 1) {
    expect(refusals < 3, 'the administrator cannot sign in');
    await page.fill('input[name=totp]', await unusedCode(secret));
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();
    if ((await Promise.race([page.waitForURL(/\/en\/admin(?!\/sign-in)/).then(() => 'in'), page.locator('form [role=alert]').waitFor().then(() => 'refused')])) === 'in') return refusals;
    await page.waitForTimeout(30_000 - (Date.now() % 30_000) + 1_000);
  }
}

/** The administrator gives the staff password once more, as before an important step (D-190): in a
 * journey about something else, whose sign-in may be more than ten minutes old on a slow machine.
 * `call`: a caller of the API with the staff session. */
export async function proveStaff(call) {
  const { status } = await call('POST', '/api/v1/admin/prove', { password: process.env.MARKX_DEMO_STAFF_PASSWORD || 'demo-only-staff-password-1' });
  expect(status === 200, `the staff password once more: ${status}`);
}

/** A page in both languages, checked; `part(page, lang)` of it is waited for
 * and, with a folder for `shots`, kept on a phone's and on a desktop's screen. */
export async function inBothLanguages(page, path, part, label, { shots, name } = {}) {
  for (const lang of ['am', 'en']) {
    await page.goto(`${BASE}/${lang}${path}`, { waitUntil: 'networkidle' });
    await part(page, lang).first().waitFor();
    for (const [device, size] of [['desktop', { width: 1280, height: 900 }], ['phone', PHONE.viewport]]) {
      await page.setViewportSize(size);
      await accessible(page, `${label} (${lang}, ${device})`);
      if (!shots) continue;
      await part(page, lang).first().evaluate((element) => element.scrollIntoView({ block: 'center' }));
      await page.waitForTimeout(150);
      await page.screenshot({ path: `${shots}/${name}-${device}-${lang}.png` });
    }
  }
}

/** What a page sends to a phone that has never been here, before pictures, in
 * KB: counted as in e2e/page-weight.mjs. */
export async function weigh(browser, state, path) {
  const context = await browser.newContext({ viewport: PHONE.viewport, deviceScaleFactor: 1, storageState: state });
  const page = await context.newPage();
  const cdp = await context.newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
  const kinds = new Map();
  const sent = { path, all: 0, script: 0 };
  cdp.on('Network.responseReceived', ({ requestId, type }) => kinds.set(requestId, type));
  cdp.on('Network.loadingFinished', ({ requestId, encodedDataLength }) => {
    const kind = kinds.get(requestId);
    if (kind === 'Image') return;
    sent.all += encodedDataLength / 1024;
    if (kind === 'Script') sent.script += encodedDataLength / 1024;
  });
  const answer = await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });
  expect(answer?.ok() && page.url() === `${BASE}${path}`, `${path} answered ${answer?.status()} and led to ${page.url()}: not the page to weigh`);
  await context.close();
  return sent;
}
/** "/am/account 209.8 KB, script 169.1 KB". */
export const weightOf = ({ path, all, script }) => `${path.replace(/[0-9a-f-]{36}/g, '…')} ${all.toFixed(1)} KB, script ${script.toFixed(1)} KB`;

/** A photo that a journey paints itself, as from a camera. Chromium has nothing to take a picture of before the
 * page has been on the screen once ("Unable to capture screenshot"), which happens in the first moment after its
 * start: so the painting is on the screen first. */
export async function painted(page, html, options = {}) {
  await page.setContent(html);
  await page.evaluate(() => new Promise((seen) => requestAnimationFrame(() => requestAnimationFrame(seen))));
  for (let left = 3; ; left -= 1) {
    try {
      return await page.screenshot(options);
    } catch (error) {
      if (!left || !`${error}`.includes('Unable to capture screenshot')) throw error;
      await page.waitForTimeout(250);
    }
  }
}
