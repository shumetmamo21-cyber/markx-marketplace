// What a page runs when its network goes (D-203, `lib/phone/gone.ts`). A phone's own program answers this
// address, also without a network. From here it comes where that program was just taken away.
import { goneProgram, PROGRAM } from "@/lib/phone/program";

export const dynamic = "force-dynamic";

export const GET = async (): Promise<Response> => new Response(await goneProgram(), PROGRAM);
