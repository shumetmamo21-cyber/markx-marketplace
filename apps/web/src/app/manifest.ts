import type { MetadataRoute } from "next";

import { BRAND } from "@/lib/brand";
import { phoneOn } from "@/lib/phone/server";
import { COLOURS } from "@/lib/theme";

export const dynamic = "force-dynamic";

// MarkX on a phone's home screen: its icon and its name (D-141), in a window of its own (D-203, which
// changes P-141-4). Where that is switched off it opens as a normal page in the browser, as before.
export default async function manifest(): Promise<MetadataRoute.Manifest> {
  return {
    id: "/",
    name: BRAND,
    short_name: BRAND,
    start_url: "/",
    scope: "/",
    display: (await phoneOn()) === false ? "browser" : "standalone",
    background_color: COLOURS.paper,
    theme_color: COLOURS.highland,
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
