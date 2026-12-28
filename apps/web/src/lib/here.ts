import "server-only";

import { cookies } from "next/headers";
import { cache } from "react";

import { type MyPlace, PLACE_COOKIE, readPlace } from "./my-place";

/** Where the buyer's goods should go, as their browser remembers it (D-180), or null. */
export const myPlace = cache(async (): Promise<MyPlace | null> => readPlace((await cookies()).get(PLACE_COOKIE)?.value));
