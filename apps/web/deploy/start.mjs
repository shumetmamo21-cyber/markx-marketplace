// The production image's command (D-091): check the environment, then start
// Next.js's standalone server. A refused setting exits with status 2 before
// anything listens.
import cluster from "node:cluster";

import { webEnvironmentProblems, webEnvironmentWarnings } from "./check-env.mjs";
import { howManyProcesses, memoryOfEach, shareTheWork } from "./processes.mjs";
import { writeMediaOrigin } from "./media-origin.mjs";

// D-199: one of several that share the work. What follows was done by the first one.
if (cluster.isWorker) {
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
  const many = howManyProcesses(process.env);
  if (many === 1) await import("../server.js");
  else shareTheWork(cluster, many, memoryOfEach(process.constrainedMemory?.() ?? 0, many));
}
