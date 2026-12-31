// The name of the marketplace, and the messages with the name in them, for the journeys (D-196).
// What a journey looks for on a page takes the name from here, so it holds with any name.
import { readFileSync } from 'node:fs';

const at = (path) => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
const name = at('../src/lib/name.json');

export const BRAND = name.latin;
export const BRAND_AM = name.amharic;
export const A_BRAND = `${name.article} ${BRAND}`;
export const A_BRAND_FIRST = A_BRAND[0].toUpperCase() + A_BRAND.slice(1);
export const FILE = name.file;
/** The first letters of a new order's number. */
export const SHORT = name.shorts[0];

const FILLED = { '[[brand]]': BRAND, '[[a brand]]': A_BRAND, '[[A brand]]': A_BRAND_FIRST, '[[brand:am]]': BRAND_AM };
export const named = (texts) =>
  typeof texts === 'string' ? texts.replace(/\[\[(?:brand|[aA] brand|brand:am)\]\]/g, (mark) => FILLED[mark])
    : texts && typeof texts === 'object' ? Object.fromEntries(Object.entries(texts).map(([key, value]) => [key, named(value)]))
      : texts;

/** Whether this server has Telegram switched on. Where it is off, the pages have other words (D-200,
 * src/lib/without-telegram.ts), and a journey looks for those. */
const methods = await fetch(`${process.env.MARKX_WEB_ORIGIN ?? 'http://localhost:3000'}/api/v1/auth/methods`).then((r) => r.json()).catch(() => ({}));
export const TELEGRAM_IS_ON = methods.telegram !== false;
const over = (texts, other) =>
  Object.fromEntries(Object.entries(texts).map(([key, text]) =>
    [key, other[key] === undefined ? text : typeof text === 'object' && typeof other[key] === 'object' ? over(text, other[key]) : other[key]]));
/** `messages/en.json` or `am.json`, as a page of this server reads them. */
export const messages = (lang) => {
  const all = named(at(`../messages/${lang}.json`));
  return TELEGRAM_IS_ON ? all : over(all, all.withoutTelegram);
};
