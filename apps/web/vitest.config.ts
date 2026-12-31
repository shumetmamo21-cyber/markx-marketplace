import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// @ts-expect-error: plain JavaScript, which the journeys run as it is
import { named } from "./e2e/name.mjs";

// The tests read the messages as a page does: with the name of the marketplace in them (D-196).
const messages = {
  name: "messages-with-the-name",
  enforce: "pre" as const,
  transform: (code: string, id: string) => (/\/messages\/(am|en)\.json$/.test(id) ? { code: JSON.stringify(named(JSON.parse(code))), map: null } : undefined),
};

export default defineConfig({
  plugins: [messages],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  test: { include: ["src/**/*.test.ts"], environment: "node" },
});
