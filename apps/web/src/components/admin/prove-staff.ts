import { browserApi } from "@/lib/api/browser";

/** The staff password once more, before an important step (D-190): for ten minutes. */
export const proveStaff = (password: string) => browserApi.POST("/api/v1/admin/prove", { body: { password } });
