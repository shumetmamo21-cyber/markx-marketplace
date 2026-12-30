import { createServer, ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";

import { describe, expect, it, vi } from "vitest";

import { BOT_CHECK_OFF_WARNING, webEnvironmentProblems, webEnvironmentWarnings } from "../../deploy/check-env.mjs";
import { MARK, withMediaOrigin, writeMediaOrigin } from "../../deploy/media-origin.mjs";

const production = {
  MARKX_ENV: "production",
  NODE_ENV: "production",
  MARKX_API_ORIGIN: "http://api:8000",
  MARKX_PUBLIC_ORIGIN: "https://markx.example",
  MARKX_MEDIA_ORIGIN: "https://media.markx.example",
  MARKX_TURNSTILE_SITE_KEY: "test-only-site-key",
};

describe("webEnvironmentProblems (D-091)", () => {
  it("accepts a complete staging or production environment", () => {
    expect(webEnvironmentProblems(production)).toEqual([]);
    expect(webEnvironmentProblems({ ...production, MARKX_ENV: "staging" })).toEqual([]);
  });

  it("requires nothing on a laptop or in CI", () => {
    expect(webEnvironmentProblems({})).toEqual([]);
    expect(webEnvironmentProblems({ MARKX_ENV: "local" })).toEqual([]);
    expect(webEnvironmentProblems({ MARKX_ENV: "test", NODE_ENV: "production" })).toEqual([]);
  });

  it("refuses an unknown stage instead of treating it as a laptop", () => {
    expect(webEnvironmentProblems({ MARKX_ENV: "prod" })).toEqual([
      'MARKX_ENV must be local, test, staging or production, not "prod"',
    ]);
  });

  it.each([
    ["NODE_ENV", "development", "NODE_ENV must be production"],
    ["MARKX_API_ORIGIN", undefined, "MARKX_API_ORIGIN"],
    ["MARKX_API_ORIGIN", "http://api:8000/api", "MARKX_API_ORIGIN"],
    ["MARKX_PUBLIC_ORIGIN", "http://markx.example", "MARKX_PUBLIC_ORIGIN"],
    ["MARKX_PUBLIC_ORIGIN", undefined, "MARKX_PUBLIC_ORIGIN"],
    ["MARKX_MEDIA_ORIGIN", undefined, "MARKX_MEDIA_ORIGIN"],
    ["MARKX_MEDIA_ORIGIN", "http://media.markx.example", "MARKX_MEDIA_ORIGIN"],
    ["MARKX_MEDIA_ORIGIN", "https://markx.example", "on its own domain"],
    ["MARKX_TURNSTILE_SITE_KEY", undefined, "MARKX_TURNSTILE_SITE_KEY must be set"],
    ["MARKX_TURNSTILE_SITE_KEY", "1x00000000000000000000AA", "not a Cloudflare test key"],
    ["MARKX_HSTS_MAX_AGE", "31536000", "the reverse proxy sends HSTS"],
  ])("refuses %s=%s by name", (name, value, expected) => {
    const problems = webEnvironmentProblems({ ...production, [name]: value });
    expect(problems).toHaveLength(1);
    expect(problems[0]).toContain(expected);
  });

  it("never repeats a value in a refusal", () => {
    const problems = webEnvironmentProblems({ ...production, MARKX_TURNSTILE_SITE_KEY: "1x00000000000000000000AA" });
    expect(problems.join(" ")).not.toContain("1x00000000000000000000AA");
  });
});

describe("the bot check switched off on a real server (D-111, PROVISIONAL P-111-1)", () => {
  const off = { ...production, MARKX_BOT_CHECK_PROVIDER: "off", MARKX_TURNSTILE_SITE_KEY: undefined };

  it("starts without a site key when MARKX_BOT_CHECK_PROVIDER is off", () => {
    expect(webEnvironmentProblems(off)).toEqual([]);
    expect(webEnvironmentProblems({ ...off, MARKX_ENV: "staging" })).toEqual([]);
  });

  it("says so loudly at start-up, in English and in Amharic", () => {
    const warnings = webEnvironmentWarnings(off);
    expect(warnings).toEqual(BOT_CHECK_OFF_WARNING);
    expect(warnings).toHaveLength(2);
    expect(warnings[0]).toContain("THE 'ARE YOU A PERSON' CHECK (TURNSTILE) IS OFF");
    expect(warnings[0]).toContain("PROVISIONAL P-111-1");
    expect(warnings[1]).toContain("ጠፍቷል");
    expect(warnings[1]).toContain("P-111-1");
  });

  it("stays silent while the check is on, and on a laptop", () => {
    expect(webEnvironmentWarnings(production)).toEqual([]);
    expect(webEnvironmentWarnings({ ...production, MARKX_BOT_CHECK_PROVIDER: "turnstile" })).toEqual([]);
    expect(webEnvironmentWarnings({ MARKX_ENV: "local", MARKX_BOT_CHECK_PROVIDER: "off" })).toEqual([]);
  });

  it("needs the site key exactly when the check is not off, and refuses a test key then", () => {
    expect(webEnvironmentProblems(off)).toEqual([]);
    expect(webEnvironmentProblems({ ...off, MARKX_TURNSTILE_SITE_KEY: "1x00000000000000000000AA" })).toEqual([]);
    for (const provider of [undefined, "turnstile", "fake", "of"]) {
      const env = { ...production, MARKX_BOT_CHECK_PROVIDER: provider };
      expect(webEnvironmentProblems({ ...env, MARKX_TURNSTILE_SITE_KEY: undefined })).toEqual([
        "MARKX_TURNSTILE_SITE_KEY must be set (the public site key of the site's own widget)",
      ]);
      expect(webEnvironmentProblems({ ...env, MARKX_TURNSTILE_SITE_KEY: "1x00000000000000000000AA" })).toEqual([
        "MARKX_TURNSTILE_SITE_KEY must be a real site key, not a Cloudflare test key",
      ]);
    }
  });

  it("starts at the launch address, 35-234-81-91.sslip.io, with Google serving the pictures (D-111)", () => {
    const launch = {
      MARKX_ENV: "production",
      NODE_ENV: "production",
      MARKX_API_ORIGIN: "http://api:8000",
      MARKX_PUBLIC_ORIGIN: "https://35-234-81-91.sslip.io",
      MARKX_MEDIA_ORIGIN: "https://markx-pictures-284929371615.storage.googleapis.com",
      MARKX_BOT_CHECK_PROVIDER: "off",
      MARKX_TURNSTILE_SITE_KEY: "",
    };
    expect(webEnvironmentProblems(launch)).toEqual([]);
    expect(webEnvironmentWarnings(launch)).toEqual(BOT_CHECK_OFF_WARNING);
  });

  it("keeps every other production rule while the check is off", () => {
    const problems = webEnvironmentProblems({ ...off, MARKX_MEDIA_ORIGIN: "https://markx.example" });
    expect(problems).toEqual(["MARKX_MEDIA_ORIGIN must be on its own domain, not the site's"]);
  });
});

describe("where the pictures lie is said when the web server starts (D-194)", () => {
  const POLICY = `default-src 'self'; img-src 'self' data: blob: ${MARK}; font-src 'self'`;
  it("stands in the security policy letter for letter as if it had been built in", () => {
    expect(withMediaOrigin(POLICY, "https://media.markx.example")).toBe("default-src 'self'; img-src 'self' data: blob: https://media.markx.example; font-src 'self'");
    expect(withMediaOrigin(POLICY, "")).toBe("default-src 'self'; img-src 'self' data: blob:; font-src 'self'");
    expect(withMediaOrigin([POLICY, "x"], "https://a.example")[0]).toContain("blob: https://a.example;");
    expect(withMediaOrigin(7, "https://a.example")).toBe(7);
  });

  it("reaches the browser however an answer sets its headers", async () => {
    const own = { setHeader: ServerResponse.prototype.setHeader, appendHeader: ServerResponse.prototype.appendHeader, writeHead: ServerResponse.prototype.writeHead };
    writeMediaOrigin("https://media.markx.example");
    const server = createServer((request, response) => {
      if (request.url === "/set") response.setHeader("Content-Security-Policy", POLICY);
      if (request.url === "/append") response.appendHeader("Content-Security-Policy", POLICY);
      if (request.url === "/head") return response.writeHead(200, { "Content-Security-Policy": POLICY }).end();
      if (request.url === "/words") return response.writeHead(200, "Fine", { "Content-Security-Policy": POLICY }).end();
      if (request.url === "/list") return response.writeHead(200, ["Content-Security-Policy", POLICY]).end();
      response.end("x");
    });
    try {
      await new Promise<void>((ready) => server.listen(0, "127.0.0.1", ready));
      const { port } = server.address() as AddressInfo;
      for (const path of ["/set", "/append", "/head", "/words", "/list"]) {
        const answer = await fetch(`http://127.0.0.1:${port}${path}`);
        expect(answer.headers.get("content-security-policy"), path).toBe(POLICY.replace(MARK, "https://media.markx.example"));
      }
    } finally {
      Object.assign(ServerResponse.prototype, own);
      server.close();
    }
  });

  it("is a mark in the production image's build alone", async () => {
    const policy = async () => {
      vi.resetModules();
      const [first] = await (await import("../../next.config")).default.headers!();
      return first!.headers.find((one) => one.key === "Content-Security-Policy")!.value;
    };
    vi.stubEnv("MARKX_MEDIA_ORIGIN", "https://media.markx.example");
    const built = await policy();
    expect(built).toContain("img-src 'self' data: blob: https://media.markx.example;");
    vi.stubEnv("MARKX_NEXT_OUTPUT", "standalone");
    const marked = await policy();
    expect(marked).not.toContain("media.markx.example");
    expect(withMediaOrigin(marked, "https://media.markx.example")).toBe(built);
    vi.unstubAllEnvs();
  });
});
