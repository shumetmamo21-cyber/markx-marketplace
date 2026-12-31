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

/** Starts them, puts a new one where one has died, and ends all of them together. */
export function shareTheWork(cluster, many, mib, { on = process, exit = process.exit, now = Date.now, say = console.error } = {}) {
  let ending = false;
  let died = [];
  if (mib) cluster.setupPrimary({ execArgv: [...process.execArgv, `--max-old-space-size=${mib}`] });
  for (let i = 0; i < many; i += 1) cluster.fork();

  cluster.on("exit", (one, code, signal) => {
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
