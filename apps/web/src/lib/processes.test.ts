// Several processes of the website share one port on a bigger machine (D-199, deploy/processes.mjs).
import { type ChildProcess, spawn } from "node:child_process";
import type { Cluster } from "node:cluster";
import { EventEmitter } from "node:events";
import { cpSync, mkdtempSync, writeFileSync } from "node:fs";
import { createServer as createApi } from "node:http";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";

import { webEnvironmentProblems } from "../../deploy/check-env.mjs";
import { howManyProcesses, memoryOfEach, shareTheWork } from "../../deploy/processes.mjs";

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
async function begin(many: string, server?: string, more: Record<string, string> = {}) {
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
    env: { PATH: process.env.PATH, NODE_ENV: "production", PORT: String(port), MARKX_WEB_PROCESSES: many, ...more },
    stdio: "ignore",
  });
  running.push(child);
  const ended = new Promise<number | null>((done) => child.on("exit", (code) => done(code)));
  const ask = async (where = "/"): Promise<[number, string[]]> => (await fetch(`http://127.0.0.1:${port}${where}`, { signal: AbortSignal.timeout(1_000) })).json();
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
  it("is one when nothing is said, beside the one that looks after it", async () => {
    expect(howManyProcesses({})).toBe(1);
    const site = await begin("");
    await until(async () => (await site.who(4)).size === 1);
    const [only, ...more] = await site.who(4);
    expect(more).toEqual([]);
    // The first process draws no pages: a loop without an end in one page would stop it too (D-206).
    expect(only).not.toBe(site.child.pid);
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

  it("is started anew by itself when it hangs, and one that only takes long is left alone", async () => {
    // The API hears of it, and of nothing else (D-211).
    const told: string[] = [];
    const api = createApi((q, a) => {
      told.push([q.method, q.url, q.headers["x-markx-website"]].join(" "));
      a.writeHead(204).end();
    }).listen(0, "127.0.0.1");
    await new Promise((done) => api.on("listening", done));
    const site = await begin("", `require("node:http").createServer((q, a) => {
      if (q.url === "/hangs") for (;;);
      if (q.url === "/long") { const end = Date.now() + 700; while (Date.now() < end); }
      a.setHeader("connection", "close"); a.end(JSON.stringify([process.pid, process.execArgv]));
    }).listen(process.env.PORT, "127.0.0.1");
    process.on("SIGTERM", () => process.exit(0));`, { MARKX_WEB_SILENT_MS: "2500", MARKX_API_ORIGIN: `http://127.0.0.1:${(api.address() as { port: number }).port}` });
    await until(async () => (await site.who(2)).size === 1);
    const [before] = await site.who(1);
    await site.ask("/long");
    expect([...(await site.who(1))]).toEqual([before]);
    await expect(site.ask("/hangs")).rejects.toThrow();
    await until(async () => ![...(await site.who(1))].includes(before!));
    expect((await site.who(4)).size).toBe(1);
    expect(told).toEqual(["POST /api/v1/website/hung 1"]);
    api.close();
    site.child.kill("SIGTERM");
    expect(await site.ended).toBe(0);
  }, 30_000);

  it("are all left alone when the whole machine stood still", async () => {
    let clock = 0;
    const ended: string[] = [];
    const cluster = Object.assign(new EventEmitter(), {
      workers: { 1: { id: 1, process: { kill: (signal: string) => ended.push(signal) } } },
      setupPrimary: () => undefined,
      fork: () => cluster.emit("fork", cluster.workers[1]),
    });
    const passes = async (ms: number) => { clock += ms; await vi.advanceTimersByTimeAsync(5_000); };
    vi.useFakeTimers();
    try {
      shareTheWork(cluster as unknown as Cluster, 1, 0, { on: new EventEmitter(), exit: () => undefined, now: () => clock, say: () => undefined });
      await passes(600_000);
      expect(ended).toEqual([]);
      // And one that stays silent while the time goes on as usual is ended.
      for (let i = 0; i < 11; i += 1) await passes(5_000);
      expect(ended[0]).toBe("SIGKILL");
    } finally {
      vi.useRealTimers();
    }
  });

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
