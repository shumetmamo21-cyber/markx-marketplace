import type { NextConfig } from "next";

import { MARK } from "./deploy/media-origin.mjs";

// The browser sees one origin (blueprint F.5): /api goes to the API, the rest
// to this app. In production the reverse proxy does this; in development the
// rewrite below does it, so cookies and the CSRF check behave the same.
const apiOrigin = process.env.MARKX_API_ORIGIN ?? "http://127.0.0.1:8000";
const isDev = process.env.NODE_ENV !== "production";

// Security headers on every page (SEC-5, D-084).
//
// The Content Security Policy limits where a page may load from and send to:
// this site only, plus the picture CDN when MARKX_MEDIA_ORIGIN names one
// (F.6). Scripts still allow 'unsafe-inline' because Next.js writes its own
// small inline start-up scripts; a nonce per request would remove that but
// make every page dynamic, so it is a separate, measured change. Development
// adds 'unsafe-eval', which Next's fast refresh needs.
//
// HSTS ("always use HTTPS here") is sent only when MARKX_HSTS_MAX_AGE is set
// at build time, because once a browser has seen it, the site cannot go back
// to plain HTTP for that long. Set it when HTTPS is confirmed end to end; the
// API sends it by itself on staging and production, which refuse to start
// without an https:// origin.
//
// The production image is built once for every server (D-194): it has a mark where
// the address of the pictures stands, and its start (deploy/start.mjs) writes the
// server's own there. Everywhere else the address is that of the build, as before.
const standalone = process.env.MARKX_NEXT_OUTPUT === "standalone";
const mediaOrigin = standalone ? MARK : (process.env.MARKX_MEDIA_ORIGIN ?? "");
// Cloudflare Turnstile on the sign-in page (D-085): its script and its frame.
// Nothing else from Cloudflare is allowed; the page sends the token to our
// own API, which asks Cloudflare itself.
const turnstileOrigin = "https://challenges.cloudflare.com";
const hstsMaxAge = process.env.MARKX_HSTS_MAX_AGE ?? "";

const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline' ${turnstileOrigin}${isDev ? " 'unsafe-eval'" : ""}`,
  `frame-src ${turnstileOrigin}`,
  "style-src 'self' 'unsafe-inline'",
  `img-src 'self' data: blob:${mediaOrigin ? ` ${mediaOrigin}` : ""}`,
  "font-src 'self'",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  // The place of the phone: for MarkX's own pages alone, where a shop taps "Use
  // my phone's location" for its map point; the phone still asks its owner.
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(self), payment=(), usb=()" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  ...(/^\d+$/.test(hstsMaxAge) ? [{ key: "Strict-Transport-Security", value: `max-age=${hstsMaxAge}` }] : []),
];

const framedByTelegram = securityHeaders
  .filter(({ key }) => key !== "X-Frame-Options")
  .map((header) => (header.key === "Content-Security-Policy" ? { ...header, value: csp.replace("frame-ancestors 'none'", "frame-ancestors https://web.telegram.org") } : header));

// The production image (apps/web/Dockerfile, D-091) builds the minimal
// self-contained server; `npm run build` and `npm run start` on a laptop and
// in CI keep the ordinary output, which `next start` needs. Like everything in
// this file, it is decided at build time (`standalone`, above).
const nextConfig: NextConfig = {
  ...(standalone ? { output: "standalone" as const } : {}),
  poweredByHeader: false,
  reactStrictMode: true,
  // On a laptop and in the journeys the API stands behind the rewrite below, which passes on
  // the first 10 MB of a body unless told otherwise: a paper as a phone's camera writes it is
  // larger (D-156). On a server nginx hands these requests to the API itself.
  experimental: { proxyClientMaxBodySize: "66mb" },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiOrigin}/api/:path*` }];
  },
  async headers() {
    // Not /api: the API sets its own headers on its own responses. And for the one page that Telegram
    // opens first (D-202) all the same but this: Telegram's own site may show it in a frame. It shows
    // nothing about anybody there, only the button that opens the site beside it.
    return [
      { source: "/((?!api/|(?:am|en)/tg$).*)", headers: securityHeaders },
      { source: "/:lang(am|en)/tg", headers: framedByTelegram },
    ];
  },
};

export default nextConfig;
