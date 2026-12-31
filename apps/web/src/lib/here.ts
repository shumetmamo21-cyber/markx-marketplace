import { cookieName, isSecure } from "./cookies";
import "server-only";

import { cookies } from "next/headers";
import { cache } from "react";

import { type MyPlace, readPlace } from "./my-place";

/** Where the buyer's goods should go, as their browser remembers it (D-180), or null. */
export const myPlace = cache(async (): Promise<MyPlace | null> => readPlace((await cookies()).get(cookieName("place", isSecure()))?.value));
