import type { MetadataRoute } from "next";

import { BRAND } from "@/lib/brand";
import { COLOURS } from "@/lib/theme";

// MarkX on a phone's home screen (D-141): its icon and its name. It opens as a normal
// page in the browser (PROVISIONAL P-141-4).
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: BRAND,
    short_name: BRAND,
    start_url: "/",
    display: "browser",
    background_color: COLOURS.paper,
    theme_color: COLOURS.highland,
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
