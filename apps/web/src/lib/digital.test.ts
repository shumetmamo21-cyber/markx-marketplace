import { describe, expect, it } from "vitest";

import {
  checkoutReady,
  cleanKey,
  DIGITAL_FILE_ACCEPT,
  DIGITAL_PAYMENTS,
  digitalFileProblem,
  digitalStage,
  fileSize,
  isDigitalKind,
  keyField,
  looksLikeDownloadLink,
  releaseRequest,
} from "./digital";
import { BRAND } from "@/lib/brand";

function form(values: Record<string, string>) {
  return { get: (name: string) => (name in values ? (values[name] ?? null) : null) };
}

describe("digital items (D-115)", () => {
  it("know the three ways a buyer gets one", () => {
    expect(["file", "key", "link"].every(isDigitalKind)).toBe(true);
    expect(isDigitalKind("program")).toBe(false);
    expect(isDigitalKind(null)).toBe(false);
  });

  it(`offer only the file types ${BRAND} keeps, never a program or an archive`, () => {
    for (const kept of ["image/jpeg", "image/png", "image/webp", "application/pdf", "application/epub+zip", "audio/mpeg", ".pdf", ".epub", ".mp3"]) {
      expect(DIGITAL_FILE_ACCEPT.split(",")).toContain(kept);
    }
    for (const refused of [".exe", ".apk", ".zip", ".msi", "application/zip", "application/x-msdownload"]) {
      expect(DIGITAL_FILE_ACCEPT.split(",")).not.toContain(refused);
    }
  });

  it("refuse an empty file or one over 20 MB before sending it", () => {
    expect(digitalFileProblem({ size: 0 })).toBe("digital_file_empty");
    expect(digitalFileProblem({ size: 20_000_001 })).toBe("digital_file_too_large");
    expect(digitalFileProblem({ size: 20_000_000 })).toBeNull();
  });

  it("show sizes in KB and MB", () => {
    expect(fileSize(850_000)).toBe("850 KB");
    expect(fileSize(400)).toBe("1 KB");
    expect(fileSize(1_234_567)).toBe("1.2 MB");
    expect(fileSize(18_600_000)).toBe("19 MB");
  });

  it("take only a plain https download link", () => {
    expect(looksLikeDownloadLink(" https://downloads.example.com/guide.pdf?token=abc ")).toBe(true);
    for (const refused of ["http://example.com/x", "https://localhost/x", "https://user:pw@example.com/x", "https://exa mple.com/x", "ftp://example.com/x", "", `https://example.com/${"x".repeat(500)}`]) {
      expect(looksLikeDownloadLink(refused), refused).toBe(false);
    }
  });

  it("take a licence key as one plain line of up to 500 characters", () => {
    expect(cleanKey("  ABCD-1234 EFGH  ")).toBe("ABCD-1234 EFGH");
    expect(cleanKey("   ")).toBeNull();
    expect(cleanKey("A\nB")).toBeNull();
    expect(cleanKey("A B")).toBeNull();
    expect(cleanKey("x".repeat(501))).toBeNull();
    expect(cleanKey("x".repeat(500))).toHaveLength(500);
  });
});

describe("releaseRequest", () => {
  const items = [
    { id: "line-file", digital_delivery: "file" },
    { id: "line-key", digital_delivery: "key" },
  ];

  it("sends the way the buyer paid and each key line's key", () => {
    expect(releaseRequest(form({ method: "telebirr", [keyField("line-key")]: " KEY-1 " }), items)).toEqual({
      method: "telebirr",
      digital_keys: { "line-key": "KEY-1" },
    });
  });

  it("never records cash for a digital item", () => {
    expect(DIGITAL_PAYMENTS).not.toContain("cash");
    expect(releaseRequest(form({ method: "cash", [keyField("line-key")]: "KEY-1" }), items)).toBeNull();
  });

  it("sends nothing while a key is missing or is not one line", () => {
    expect(releaseRequest(form({ method: "ethqr" }), items)).toBeNull();
    expect(releaseRequest(form({ method: "ethqr", [keyField("line-key")]: "A\nB" }), items)).toBeNull();
    // A file or link order needs no key.
    expect(releaseRequest(form({ method: "bank_transfer" }), [items[0]!])).toEqual({ method: "bank_transfer", digital_keys: {} });
  });
});

describe("checkoutReady", () => {
  const delivered = { is_digital: false };

  it("goes on with a digital cart at once, with no address", () => {
    expect(checkoutReady({ cart: { is_digital: true }, addressId: "", zone: undefined, readForZone: undefined })).toBe(true);
  });

  it("waits for an address and the cart read for its zone before anything is delivered", () => {
    expect(checkoutReady({ cart: null, addressId: "a-1", zone: "bole", readForZone: "bole" })).toBe(false);
    expect(checkoutReady({ cart: delivered, addressId: "", zone: undefined, readForZone: undefined })).toBe(false);
    // An address was just saved: the cart on screen was read before it, for no zone.
    expect(checkoutReady({ cart: delivered, addressId: "a-1", zone: "bole", readForZone: undefined })).toBe(false);
    // Another address chosen: the cart on screen is still the other zone's.
    expect(checkoutReady({ cart: delivered, addressId: "a-2", zone: "piassa", readForZone: "bole" })).toBe(false);
    expect(checkoutReady({ cart: delivered, addressId: "a-1", zone: "bole", readForZone: "bole" })).toBe(true);
  });
});

describe("digitalStage", () => {
  it("follows a digital part from the shop's answer to the release", () => {
    expect(digitalStage({ status: "placed" })).toBe("waiting_shop");
    expect(digitalStage({ status: "confirmed", paid_at: null })).toBe("pay_shop");
    expect(digitalStage({ status: "delivered", paid_at: "2026-12-03T10:00:00Z" })).toBe("released");
    expect(digitalStage({ status: "completed", paid_at: "2026-12-03T10:00:00Z" })).toBe("released");
    expect(digitalStage({ status: "disputed", paid_at: "2026-12-03T10:00:00Z" })).toBe("released");
    for (const status of ["declined", "expired", "cancelled", "refunded"]) {
      expect(digitalStage({ status }), status).toBe("closed");
    }
  });
});
