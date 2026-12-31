// Several processes of the website share one port on a bigger machine (D-199, deploy/processes.mjs).
import { type ChildProcess, spawn } from "node:child_process";
import { cpSync, mkdtempSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";

import { webEnvironmentProblems } from "../../deploy/check-env.mjs";
import { howManyProcesses, memoryOfEach } from "../../deploy/processes.mjs";

const running: ChildProcess[] = [];
afterEach(() => {
  for (const one of running.splice(0)) one.kill("SIGKILL");
});

async function freePort(): Promise<number> {
  return new Promise((done) => {
    const server = createServer().listen(0, "127.0.0.1", () => {
      const { port } = server.address() as { port: number };
      server.close(() => done(port));
    });
  });
}

/** The image's own start, before a small server that says which process answers. */
async function begin(many: string, server?: string) {
  const app = mkdtempSync(path.join(tmpdir(), "markx-web-"));
  cpSync("deploy", path.join(app, "deploy"), { recursive: true });
  writeFileSync(path.join(app, "package.json"), '{"type": "commonjs"}');
  writeFileSync(
    path.join(app, "server.js"),
    server ??
      `require("node:http").createServer((q, a) => { a.setHeader("connection", "close"); a.end(JSON.stringify([process.pid, process.execArgv])); }).listen(process.env.PORT, "127.0.0.1");
       process.on("SIGTERM", () => process.exit(0));`,
  );
  const port = await freePort();
  const child = spawn(process.execPath, ["deploy/start.mjs"], {
    cwd: app,
    env: { PATH: process.env.PATH, NODE_ENV: "production", PORT: String(port), MARKX_WEB_PROCESSES: many },
    stdio: "ignore",
  });
  running.push(child);
  const ended = new Promise<number | null>((done) => child.on("exit", (code) => done(code)));
  const ask = async (): Promise<[number, string[]]> => (await fetch(`http://127.0.0.1:${port}/`, { signal: AbortSignal.timeout(1_000) })).json();
  const who = async (times: number) => {
    const pids = new Set<number>();
    for (let i = 0; i < times; i += 1) pids.add((await ask())[0]);
    return pids;
  };
  return { child, ended, ask, who };
}

const until = async (what: () => Promise<boolean>) => {
  for (let i = 0; i < 200; i += 1) {
    if (await what().catch(() => false)) return;
    await new Promise((done) => setTimeout(done, 50));
  }
  throw new Error("it did not come");
};

describe("the processes of the website", () => {
  it("is one, as before, when nothing is said", async () => {
    expect(howManyProcesses({})).toBe(1);
    const site = await begin("");
    await until(async () => (await site.who(4)).size === 1);
    expect([...(await site.who(4))]).toEqual([site.child.pid]);
  });

  it("are as many as were said, all of them answer, and one that dies is replaced", async () => {
    const site = await begin("3");
    await until(async () => (await site.who(9)).size === 3);
    const before = await site.who(9);
    expect(before.has(site.child.pid ?? 0)).toBe(false);
    const gone = [...before][0]!;
    process.kill(gone, "SIGKILL");
    await until(async () => {
      const now = await site.who(9);
      return now.size === 3 && !now.has(gone);
    });
  }, 20_000);

  it("end together when the container is told to stop", async () => {
    const site = await begin("2");
    await until(async () => (await site.who(6)).size === 2);
    const all = await site.who(6);
    site.child.kill("SIGTERM");
    expect(await site.ended).toBe(0);
    for (const pid of all) expect(() => process.kill(pid, 0)).toThrow();
  }, 20_000);

  it("end with a failure when they cannot start, so that Docker and the watch see it", async () => {
    const site = await begin("2", "process.exit(3);");
    expect(await site.ended).toBe(1);
  }, 20_000);

  it("share the memory of the container between them", () => {
    expect(memoryOfEach(896 * 1024 * 1024, 2)).toBe(268);
    expect(memoryOfEach(0, 2)).toBe(0);
    expect(memoryOfEach(2 ** 63, 2)).toBe(0); // no limit
  });

  it("are refused at the start when the number is none", () => {
    for (const wrong of ["0", "-1", "two", "17", "1.5"]) {
      expect(() => howManyProcesses({ MARKX_WEB_PROCESSES: wrong })).toThrow("MARKX_WEB_PROCESSES");
      expect(webEnvironmentProblems({ MARKX_ENV: "production", MARKX_WEB_PROCESSES: wrong }).join()).toContain("MARKX_WEB_PROCESSES");
    }
  });
});
