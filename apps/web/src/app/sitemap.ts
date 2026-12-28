import type { MetadataRoute } from "next";

import { serverApi } from "@/lib/api/server";
import { LOCALES } from "@/lib/i18n";
import { siteAddress } from "@/lib/link-card";

export const dynamic = "force-dynamic";

/** The public pages that are not a product, a shop or a category. */
export const PUBLIC_PAGES = ["", "/categories", "/selling", "/help", "/ask", "/banned-items"];

// Every page that everybody may open, each in both languages (D-141).
export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const site = siteAddress();
  if (!site) return [];
  const { data } = await (await serverApi()).GET("/api/v1/catalog/public-pages", {});
  // An error, and not a short list: a search engine would take the rest for gone.
  if (!data) throw new Error("the list of public pages could not be read");
  const paths = [
    ...PUBLIC_PAGES,
    ...data.categories.map((slug) => `/c/${slug}`),
    ...data.stores.map((slug) => `/s/${slug}`),
    ...data.products.map((slug) => `/p/${slug}`),
  ];
  return paths.flatMap((path) => {
    const languages = Object.fromEntries(LOCALES.map((lang) => [lang, new URL(`/${lang}${path}`, site).href]));
    return LOCALES.map((lang) => ({ url: languages[lang]!, alternates: { languages } }));
  });
}
