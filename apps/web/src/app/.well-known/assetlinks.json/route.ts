import { serverApi } from "@/lib/api/server";

export const dynamic = "force-dynamic";

/** What Android reads before a link to this site opens the app, and before the app shows it without the
 * bar with the address (D-204): the site says which apps are its own (`app.trusted`). */
export async function GET() {
  const { data } = await (await serverApi()).GET("/api/v1/app-links", {}).catch(() => ({ data: undefined }));
  // Nobody is told "none" because the API did not answer: a phone would remember it.
  if (!data) return new Response(null, { status: 503, headers: { "Cache-Control": "no-store" } });
  const links = Object.entries(data).map(([name, prints]) => ({
    relation: ["delegate_permission/common.handle_all_urls"],
    target: { namespace: "android_app", package_name: name, sha256_cert_fingerprints: prints },
  }));
  return Response.json(links, { headers: { "Cache-Control": "public, max-age=300" } });
}
