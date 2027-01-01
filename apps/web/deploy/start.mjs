// The production image's command (D-091): check the environment, then start
// Next.js's standalone server. A refused setting exits with status 2 before
// anything listens.
import cluster from "node:cluster";

import { webEnvironmentProblems, webEnvironmentWarnings } from "./check-env.mjs";
import { howManyProcesses, memoryOfEach, patience, sayThatIAmHere, shareTheWork, tellTheApi } from "./processes.mjs";
import { writeMediaOrigin } from "./media-origin.mjs";

// D-199: one of several that share the work. What follows was done by the first one.
if (cluster.isWorker) {
  sayThatIAmHere(process, patience(process.env).every);
  await import("../server.js");
} else {
  await begin();
}

async function begin() {
  const problems = webEnvironmentProblems(process.env);
  if (problems.length > 0) {
    console.error(`MarkX web: unsafe configuration for ${process.env.MARKX_ENV}:`);
    for (const problem of problems) console.error(`  - ${problem}`);
    process.exit(2);
  }
  // D-111: what this server runs without on purpose, said at every start.
  for (const warning of webEnvironmentWarnings(process.env)) console.warn(`MarkX web: WARNING: ${warning}`);

  // D-194: the image is the same on every server; where its pictures lie is said here.
  writeMediaOrigin((process.env.MARKX_MEDIA_ORIGIN ?? "").trim());

  // server.js is written by `next build` with output "standalone" next to this
  // folder; it reads PORT and HOSTNAME.
  // Also where one is enough: the first process is the one that sees when it hangs (D-206).
  const many = howManyProcesses(process.env);
  shareTheWork(cluster, many, many === 1 ? 0 : memoryOfEach(process.constrainedMemory?.() ?? 0, many), { ...patience(process.env), told: tellTheApi((process.env.MARKX_API_ORIGIN ?? "").trim()) });
}
