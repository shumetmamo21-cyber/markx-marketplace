import "server-only";

import { serverApi } from "./api/server";
import { LOCALES } from "./i18n";
import { siteAddress } from "./link-card";

// The list of all public pages that search engines read (D-141), in as many files as it needs (D-193).

/** The public pages that are not a product, a shop or a category. */
export const PUBLIC_PAGES = ["", "/categories", "/selling", "/help", "/ask", "/banned-items"];

export type Entry = { url: string; languages: Record<string, string> };

/** The pages of one file, each in both languages, and how many files there are. The first begins with what
 * is no product and no shop; null where there is no such file. */
export async function listedPages(file: number): Promise<{ pages: Entry[]; files: number } | null> {
  const site = siteAddress();
  if (!site) return file === 1 ? { pages: [], files: 1 } : null;
  const { data } = await (await serverApi()).GET("/api/v1/catalog/public-pages", { params: { query: { file } } });
  // An error, and not a short list: a search engine would take the rest for gone.
  if (!data) throw new Error("the list of public pages could not be read");
  if (file > data.files) return null;
  const paths = [
    ...(file === 1 ? PUBLIC_PAGES : []),
    ...data.categories.map((slug) => `/c/${slug}`),
    ...data.stores.map((slug) => `/s/${slug}`),
    ...data.products.map((slug) => `/p/${slug}`),
  ];
  const pages = paths.flatMap((path) => {
    const languages = Object.fromEntries(LOCALES.map((lang) => [lang, new URL(`/${lang}${path}`, site).href]));
    return LOCALES.map((lang) => ({ url: languages[lang]!, languages }));
  });
  return { pages, files: data.files };
}

const HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n';
const SCHEMA = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"';

/** Addresses hold short names alone, in which nothing has a meaning in XML. */
export function asFile(pages: Entry[]): string {
  const one = ({ url, languages }: Entry) =>
    `<url>\n<loc>${url}</loc>\n${Object.entries(languages).map(([lang, href]) => `<xhtml:link rel="alternate" hreflang="${lang}" href="${href}" />\n`).join("")}</url>\n`;
  return `${HEAD}<urlset ${SCHEMA} xmlns:xhtml="http://www.w3.org/1999/xhtml">\n${pages.map(one).join("")}</urlset>\n`;
}

/** The list of the files, where one is not enough. */
export function asList(files: number): string {
  const site = siteAddress();
  const all = Array.from({ length: files }, (_, before) => `<sitemap>\n<loc>${new URL(`/sitemaps/${before + 1}.xml`, site!).href}</loc>\n</sitemap>\n`);
  return `${HEAD}<sitemapindex ${SCHEMA}>\n${all.join("")}</sitemapindex>\n`;
}

export const xml = (body: string) => new Response(body, { headers: { "Content-Type": "application/xml", "Cache-Control": "public, max-age=0, must-revalidate" } });
