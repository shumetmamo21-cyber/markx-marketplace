import type { components } from "./api/schema";

export type StaffRole = components["schemas"]["StaffRole"];

/** Every role of MarkX's staff (blueprint C.4), in the order the staff page
 * offers them. Kept in a file of its own, since a page made on the server and
 * a form in the browser both read it. */
export const STAFF_ROLES: readonly StaffRole[] = ["super_admin", "operations", "support", "catalogue", "finance"];
