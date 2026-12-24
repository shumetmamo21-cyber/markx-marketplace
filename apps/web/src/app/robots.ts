import type { MetadataRoute } from "next";

import { searchEnginesMayList, siteAddress } from "@/lib/link-card";

export const dynamic = "force-dynamic";

// Nothing is closed (D-141): a chat that shows the card of a link reads this file too,
// and a search engine has to read a page to see that it is asked not to list it
// (`proxy.ts`). The list of pages is named only once they may be listed.
export default function robots(): MetadataRoute.Robots {
  const site = siteAddress();
  return {
    rules: { userAgent: "*", allow: "/" },
    ...(site && searchEnginesMayList(process.env) ? { sitemap: new URL("/sitemap.xml", site).href } : {}),
  };
}
