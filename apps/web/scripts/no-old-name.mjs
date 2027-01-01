// Reads everything that the journeys' browsers get, and finds no earlier name of the
// marketplace in it (D-196). It stands in front of any journey, which knows nothing of it:
//
//   NODE_OPTIONS="--import $PWD/scripts/no-old-name.mjs" node e2e/main-journeys.mjs
//
// Every page, script, picture with words, list and file that comes over the network is read, in
// every window of every person of the journey; and each page as it stands, with its title and what a
// screen reader is told, whenever something came. What it finds is said at the end, and the journey
// fails. While the marketplace has had one name only it fails too: there would be nothing to find.
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const now = JSON.parse(readFileSync(new URL('../../../brand/name.json', import.meta.url), 'utf8'));
const { earlier } = now;
if (!earlier.length) throw new Error('give the marketplace another name first: brand/make.py name …');
const OLD = new RegExp([...earlier.flatMap((one) => ['latin', 'amharic'].filter((which) => one[which] !== now[which] && !one.common.includes(which)).map((which) => one[which])), String.raw`\[\[(?:brand|[aA] brand|brand:am)\]\]`].join('|'));
// An order's number from before stays as it is; only the page for lost orders speaks of its letters.
const before = [...new Set(earlier.map((one) => one.short))].filter((short) => short !== now.short);
const LETTERS = new RegExp(before.length ? `(?:${before.join('|')})-` : '(?!)');
// Signatures and keys in addresses are 43 signs of chance, the word a form is held to (`csrf_token`) is 32,
// and each may hold those letters too. Nothing that
// anybody reads is so long without a space or a point; the name itself is looked for in them as well.
const OF_CHANCE = /[\w-]{32,}/g;
// The six signs of an order's number are of chance too: "AT-PVVKMX-1", the first bank reference of such an
// order, holds the letters of no earlier name. Only a whole number with today's letters is passed over.
const OUR_NUMBER = new RegExp(`(?<![A-Z0-9])${now.short}-[34679ACDEFGHJKMNPQRTUVWXY]{6}(?![A-Z0-9])`, 'g');
// What only programs say to each other: the name of a header in the web app's own code.
const OF_PROGRAMS = /X-MarkX-Client/gi;

const found = new Map();
let read = 0;
function look(where, text, letters = true) {
  read += 1;
  const plain = text.replace(OF_PROGRAMS, '');
  for (const pattern of letters ? [OLD, LETTERS] : [OLD]) {
    const at = (pattern === LETTERS ? plain.replace(OUR_NUMBER, (one) => '_'.repeat(one.length)).replace(OF_CHANCE, (one) => ' '.repeat(one.length)) : plain).search(pattern);
    if (at >= 0) found.set(where.replace(/[0-9a-f-]{36}/g, '…').replace(/\?.*/, ''), plain.slice(Math.max(0, at - 60), at + 60).replace(/\s+/g, ' '));
  }
}

const shown = () => [document.title, document.body?.innerText ?? '', ...[...document.querySelectorAll('[aria-label],[alt],[title],[placeholder],[content],input,textarea')].flatMap((one) => [...['aria-label', 'alt', 'title', 'placeholder', 'content'].map((name) => one.getAttribute(name) ?? ''), one.value ?? ''])].join('\n');
const busy = new Set();
const later = (work) => { const one = work.catch(() => {}).finally(() => busy.delete(one)); busy.add(one); };

function watch(context) {
  if (context.readsTheName) return context;
  context.readsTheName = true;
  context.on('response', (response) => {
    const type = response.headers()['content-type'] ?? '';
    const lost = /\/lost-order/.test(response.url());
    if (!/^text\/|json|javascript|xml/.test(type)) return;
    later(Promise.all([response.text(), response.allHeaders()]).then(([body, headers]) => {
      look(`${response.url()} (what came)`, body, !lost);
      look(`${response.url()} (the name of the file)`, headers['content-disposition'] ?? '');
      const page = response.frame().page();
      return page.evaluate(shown).then((words) => look(`${page.url()} (what stands there)`, words, !/\/lost-order/.test(page.url())));
    }));
  });
  return context;
}

const playwright = createRequire(import.meta.url)('playwright');
for (const engine of [playwright.chromium, playwright.firefox, playwright.webkit]) {
  const launch = engine.launch.bind(engine);
  engine.launch = async (...how) => {
    const browser = await launch(...how);
    const [context, page, close] = [browser.newContext.bind(browser), browser.newPage.bind(browser), browser.close.bind(browser)];
    browser.newContext = async (...options) => watch(await context(...options));
    browser.newPage = async (...options) => { const one = await page(...options); watch(one.context()); return one; };
    browser.close = async (...more) => { await Promise.race([Promise.all(busy), new Promise((resolve) => setTimeout(resolve, 15_000))]); return close(...more); };
    return browser;
  };
}

// What a journey asks for itself, as a chat or a search engine does.
const plainFetch = globalThis.fetch;
globalThis.fetch = async (...asked) => {
  const answer = await plainFetch(...asked);
  if (/^text\/|json|javascript|xml/.test(answer.headers.get('content-type') ?? '')) later(answer.clone().text().then((body) => look(`${answer.url} (what came)`, body, !/\/lost-order/.test(answer.url))));
  return answer;
};

process.on('beforeExit', () => Promise.all(busy));
process.on('exit', (code) => {
  console.log(`the name: ${read} texts were read, an earlier name stands in ${found.size}`);
  for (const [where, words] of found) console.log(`  ${where}: …${words}…`);
  if (!code && (found.size || read < 10)) process.exitCode = 1;
});
