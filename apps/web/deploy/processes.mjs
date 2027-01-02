// Several processes of the website on a machine with several processors (D-199). One process of Node
// draws one page at a time; with several, as many pages are drawn at the same moment. They share one
// port: the first process hands each new connection to the next one in turn.
//
// Nothing of a person is kept in a process. What each keeps for itself is what is the same for
// everybody, for five seconds (src/lib/api/same-for-all.ts): with more processes it is asked for a
// little more often, and nobody sees anything else.

const MOST = 16;

/** MARKX_WEB_PROCESSES, which each launch writes; 1 when it is not there. */
export function howManyProcesses(env) {
  const said = (env.MARKX_WEB_PROCESSES ?? "").trim();
  if (said === "") return 1;
  const many = /^\d+$/.test(said) ? Number(said) : 0;
  if (many < 1 || many > MOST) throw new Error(`MARKX_WEB_PROCESSES must be a number from 1 to ${MOST}`);
  return many;
}

/** How much each may keep before it tidies up, in MiB: Node reckons with the whole container's
 * memory in each process, so together they could outgrow it. 0: Node's own reckoning. */
export function memoryOfEach(bytesOfAll, many) {
  const mib = Math.floor(bytesOfAll / 1024 / 1024);
  // Without a limit Node says something enormous, or nothing.
  if (mib <= 0 || mib > 1024 * 1024) return 0;
  return Math.max(128, Math.floor((mib / many) * 0.6));
}

/** One that hangs (D-206): it still runs, and answers nobody, as with an endless loop. Each says every five
 * seconds that it is there; one that has said nothing for so long is ended, and a new one takes its place.
 * PROVISIONAL (P-206-1). Docker itself starts nothing anew that only hangs. */
export const SAYS_EVERY_MS = 5_000;
export const SILENT_FOR_MS = 45_000;

/** The tests wait less long than people do: MARKX_WEB_SILENT_MS is set by them alone. */
export function patience(env) {
  const silent = Number(env.MARKX_WEB_SILENT_MS) || SILENT_FOR_MS;
  return { silent, every: Math.min(SAYS_EVERY_MS, Math.ceil(silent / 5)) };
}

/** The API hears of each that hung: when it happens again and again, the watch raises an alarm (D-211). It is told
 * inside the server alone, and the site goes on whether it hears it or not. */
export function tellTheApi(origin, { ask = fetch, say = console.error } = {}) {
  return () => ask(`${origin}/api/v1/website/hung`, { method: "POST", headers: { "X-MarkX-Website": "1", "X-MarkX-Client": "website" }, signal: AbortSignal.timeout(5_000) }).then((answer) => answer.ok || say(`website: the API did not note it (${answer.status})`), () => say("website: the API could not be told"));
}

/** In each process that draws pages: it can say so only while it is not stuck. */
export function sayThatIAmHere(it = process, every = SAYS_EVERY_MS) {
  const say = () => it.connected && it.send?.("here", undefined, undefined, () => undefined);
  say();
  setInterval(say, every).unref();
}

/** Starts them, puts a new one where one has died or hangs, and ends all of them together. */
export function shareTheWork(cluster, many, mib, { on = process, exit = process.exit, now = Date.now, say = console.error, every = SAYS_EVERY_MS, silent = SILENT_FOR_MS, told = () => undefined } = {}) {
  let ending = false;
  let died = [];
  const heard = new Map();
  cluster.on("message", (one) => heard.set(one.id, now()));
  // A process gets its time from the moment it is started.
  cluster.on("fork", (one) => heard.set(one.id, now()));
  let looked = now();
  const look = () => {
    // The whole machine stood still, and this process with it: nobody hangs, and each is heard first.
    const late = now() - looked > silent / 2;
    looked = now();
    if (late) for (const id of heard.keys()) heard.set(id, looked);
    for (const one of Object.values(cluster.workers ?? {})) {
      if (!one || now() - (heard.get(one.id) ?? now()) <= silent) continue;
      say(`website: a process has not answered for ${Math.round(silent / 1000)} seconds and is ended`);
      told();
      // Also while all of them end: what hangs hears no kinder word.
      one.process.kill("SIGKILL");
    }
  };
  const looking = setInterval(look, every);
  looking.unref?.();
  if (mib) cluster.setupPrimary({ execArgv: [...process.execArgv, `--max-old-space-size=${mib}`] });
  for (let i = 0; i < many; i += 1) cluster.fork();

  cluster.on("exit", (one, code, signal) => {
    heard.delete(one.id);
    if (ending) {
      if (Object.keys(cluster.workers ?? {}).length === 0) exit(0);
      return;
    }
    // When they die as fast as they are started something is wrong with all of them. Then the
    // container ends, as it does with one process: Docker starts it again and the watch sees it.
    died = [...died.filter((at) => now() - at < 60_000), now()];
    say(`website: a process ended (${signal ?? code}), a new one takes its place`);
    if (died.length > many * 3) {
      ending = true;
      for (const other of Object.values(cluster.workers ?? {})) other?.process.kill("SIGTERM");
      exit(1);
      return;
    }
    cluster.fork();
  });
  for (const signal of ["SIGTERM", "SIGINT"]) {
    on.on(signal, () => {
      ending = true;
      const left = Object.values(cluster.workers ?? {});
      if (left.length === 0) exit(0);
      for (const one of left) one?.process.kill(signal);
    });
  }
}
