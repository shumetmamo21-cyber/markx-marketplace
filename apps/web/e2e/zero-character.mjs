// The zero character, put into an address by hand (D-137): the usual "not found"
// or "not valid", or the page as it is without it; never a server error. Asks for
// every page and every download of the site, as whoever may open it, against a
// running API (8000) and web app (3000) filled by scripts/seed_demo.py (DEMO data):
//
//   MARKX_DEMO_TOTP_SECRET=... node e2e/zero-character.mjs
//
// Every address that has a word in it gets the character in each of its words, one
// at a time; every page gets it in each value after the question mark that any page
// of the site reads.
import { readFileSync, readdirSync } from 'node:fs';

import { BASE, totp } from './phone.mjs';

const SHOP = 'merkato-mobile', PRODUCT = 'tecno-spark-20';
const ZERO = 'a%00b';
const APP = new URL('../src/app/[lang]/', import.meta.url);

function fail(message) {
  console.error(message);
  process.exit(1);
}

/** Every page.tsx and route.ts: its address, and what it reads after "?". */
const files = readdirSync(APP, { recursive: true }).map(String).filter((file) => /(^|\/)(page\.tsx|route\.ts)$/.test(file));
const read = new Set(['next', 'show', 'q', 'lang', 'zone', 'area', 'min', 'max', 'sort', 'page', 'expires', 'signature', 'code']);
const patterns = files.map((file) => {
  const source = readFileSync(new URL(file, APP), 'utf8');
  for (const [, name] of source.matchAll(/\b(?:query|search|searchParams|sp|asked)\.([a-zA-Z_]+)/g)) read.add(name);
  for (const [, names] of source.matchAll(/\{([^{}]*)\}(?:: [^=]*)? = await (?:props\.)?searchParams/g)) for (const name of names.split(',')) read.add(name.split(/[:=]/)[0].trim());
  return `/${file}`.replace(/\/(page\.tsx|route\.ts)$/, '').replace(/\/\([^)]*\)/g, '');
}).filter((pattern) => !pattern.includes('[...'));
if (patterns.length < 80) fail(`only ${patterns.length} addresses were found`);
read.delete('');

/** Somebody signed in, by the API, as `cookie`. */
async function session(steps) {
  const jar = new Map();
  const call = async (method, path, body) => {
    const answer = await fetch(`${BASE}/api/v1${path}`, { method, headers: { 'Content-Type': 'application/json', 'X-MarkX-Client': 'web', 'X-CSRF-Token': decodeURIComponent(jar.get('markx_csrf') ?? ''), cookie: [...jar].map(([k, v]) => `${k}=${v}`).join('; ') }, body: body && JSON.stringify(body) });
    for (const set of answer.headers.getSetCookie()) { const [, name, value] = /^([^=]+)=([^;]*)/.exec(set); jar.set(name, value); }
    const said = await answer.json().catch(() => null);
    if (!answer.ok) fail(`${method} ${path} answered ${answer.status}: ${JSON.stringify(said)}`);
    return said;
  };
  await steps(call);
  return { cookie: [...jar].map(([k, v]) => `${k}=${v}`).join('; '), call };
}
const byNumber = (phone) => session(async (call) => {
  await call('POST', '/auth/otp/request', { phone, language: 'en' });
  const inbox = await call('GET', `/dev/sms-inbox?phone=${phone}`);
  await call('POST', '/auth/otp/verify', { phone, code: inbox.at(-1).text.match(/\b\d{6}\b/)[0] });
});
const visitor = { cookie: '' };
const buyer = await byNumber('0911000950');
const seller = await byNumber('0911000901');
const secret = process.env.MARKX_DEMO_TOTP_SECRET || fail('MARKX_DEMO_TOTP_SECRET is not set');
// A code of the authenticator opens once: the journey before this one may have used it.
await new Promise((go) => setTimeout(go, 30_500 - (Date.now() % 30_000)));
const staff = await session((call) => call('POST', '/auth/staff/sign-in', { phone: '0911000900', password: 'demo-only-staff-password-1', totp_code: totp(secret) }));
const shopId = (await seller.call('GET', '/me')).sellers?.[0]?.seller_id ?? fail('no shop');

const KNOWN = { slug: PRODUCT, sellerId: shopId };
const asks = [];
for (const pattern of patterns) {
  const who = pattern.startsWith('/admin') && pattern !== '/admin/sign-in' ? staff : pattern.startsWith('/seller') ? seller : /^\/(account|orders|reviews|checkout|cart)/.test(pattern) ? buyer : visitor;
  const words = [...pattern.matchAll(/\[(\w+)\]/g)].map(([, word]) => word);
  const at = (zero) => pattern.replace(/\[(\w+)\]/g, (_, word) => (word === zero ? ZERO : pattern.startsWith('/s/') ? SHOP : pattern.startsWith('/c/') ? 'phones' : (KNOWN[word] ?? '00000000-0000-7000-8000-000000000000')));
  for (const word of words) asks.push([who, at(word)]);
  for (const name of read) asks.push([who, `${at(null)}?${name}=${ZERO}`]);
}

const wrong = [];
const seen = {};
async function next() {
  for (let ask; (ask = asks.pop()); ) {
    const [who, path] = ask;
    const answer = await fetch(`${BASE}/en${path}`, { headers: { cookie: who.cookie }, redirect: 'manual' });
    const body = await answer.text();
    seen[answer.status] = (seen[answer.status] ?? 0) + 1;
    // A page that fails after its first words were sent answers 200, and says so inside.
    const digest = [...body.matchAll(/data-dgst="([^"]*)"/g)].map(([, one]) => one).filter((one) => !/^NEXT_/.test(one));
    if (answer.status >= 500 || digest.length) wrong.push(`${answer.status} ${path} ${digest.join(' ')}`);
  }
}
const count = asks.length;
await Promise.all(Array.from({ length: 8 }, next));
if (wrong.length) fail(`${wrong.length} of ${count} addresses with the zero character end in an error:\n  ${wrong.sort().slice(0, 60).join('\n  ')}`);
console.log(`the zero character in ${count} addresses of ${patterns.length} pages and downloads: never a server error (${Object.entries(seen).map(([status, times]) => `${status}: ${times}`).join(', ')})`);
