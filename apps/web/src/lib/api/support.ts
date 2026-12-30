import "server-only";

import { serverApi } from "./server";

/** How people reach MarkX, as it is published ("Settings", `support.contact`); null while it is not. */
export async function supportContact(): Promise<string | null> {
  try {
    const { data } = await (await serverApi()).GET("/api/v1/help", {});
    return data?.support_contact || null;
  } catch {
    return null; // the page still says what to do; the contact is on Help
  }
}
