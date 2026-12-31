// The program that a phone keeps running for MarkX (D-203, `lib/phone/worker.ts`). Every page asks for
// it, so a phone has the newest one as soon as it opens MarkX, and each version of the site makes
// another one.
import { phoneProgram, PROGRAM } from "@/lib/phone/program";
import { phoneOn } from "@/lib/phone/server";

export const dynamic = "force-dynamic";

export async function GET(): Promise<Response> {
  const on = await phoneOn();
  // A phone keeps the one it has when it cannot have a newer one.
  return on === null ? new Response("", { ...PROGRAM, status: 503 }) : new Response(await phoneProgram(on), PROGRAM);
}
