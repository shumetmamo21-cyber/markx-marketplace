import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { sendOnce, whichFile } from "./send-once";

// D-128: what is sent again after a lost connection arrives once.

const counted = () => {
  let made = 0;
  return () => `key-${(made += 1)}`;
};
const source = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

describe("a key for what is sent", () => {
  it("is the same for the same thing sent again, and another for anything else", () => {
    const once = sendOnce(counted());
    expect(once.keyFor("Settings shows 64 GB.")).toBe("key-1");
    expect(once.keyFor("Settings shows 64 GB.")).toBe("key-1");
    // Changed before "Try again": another message, so that nothing is lost.
    expect(once.keyFor("Settings shows 64 GB, not 128.")).toBe("key-2");
    expect(once.keyFor("Settings shows 64 GB.")).toBe("key-3");
  });

  it("ends with the arrival: the same words once more are the next message", () => {
    const once = sendOnce(counted());
    expect(once.keyFor("Any news?")).toBe("key-1");
    once.arrived();
    expect(once.keyFor("Any news?")).toBe("key-2");
  });

  it("belongs to one form: two of them never share one", () => {
    const make = counted();
    expect(sendOnce(make).keyFor("Any news?")).not.toBe(sendOnce(make).keyFor("Any news?"));
  });

  it("is one the API takes, and as hard to guess as an order's", () => {
    const key = sendOnce().keyFor("anything");
    const rule = /IdempotencyKey = Annotated\[str, StringConstraints\(pattern=r"([^"]+)"\)\]/.exec(source("../../../api/markx/core/schemas.py"))?.[1];
    expect(rule, "the API's rule for a key").toBeDefined();
    expect(key).toMatch(new RegExp(rule!));
    expect(key).toMatch(/^[0-9a-f]{32}$/);
    expect(new Set(Array.from({ length: 50 }, () => sendOnce().keyFor("x"))).size).toBe(50);
  });
});

describe("a photo that is sent", () => {
  it("is told by the file as it was chosen: once made smaller it is a new one each time", () => {
    const chosen = new File(["a photo"], "box.jpg", { lastModified: 1_700_000_000_000 });
    expect(whichFile(chosen)).toBe(whichFile(new File(["a photo"], "box.jpg", { lastModified: 1_700_000_000_000 })));
    expect(whichFile(chosen)).not.toBe(whichFile(new File(["a photo"], "box.jpg", { lastModified: 1_700_000_000_001 })));
    expect(whichFile(null)).toBe("");
    // So the key is made before the photo is made smaller, which puts another file in the form.
    const upload = source("../components/PhotoUpload.tsx");
    expect(upload.indexOf("once.keyFor(")).toBeGreaterThan(0);
    expect(upload.indexOf("once.keyFor(")).toBeLessThan(upload.indexOf("withShrunkPhoto(upload)"));
    const product = source("../components/ProductForm.tsx");
    expect(product).toContain('const photos = form.getAll("photos");');
    expect(product).toContain("...photos.map(whichFile)");
  });
});
