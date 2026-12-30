import { asFile, listedPages, xml } from "@/lib/sitemap";

export const dynamic = "force-dynamic";

/** One of the files that `/sitemap.xml` names (D-193): "2.xml". */
export async function GET(_: Request, { params }: { params: Promise<{ file: string }> }): Promise<Response> {
  const number = /^([1-9]\d{0,3})\.xml$/.exec((await params).file)?.[1];
  const found = number ? await listedPages(Number(number)) : null;
  return found ? xml(asFile(found.pages)) : new Response("There is no such file.", { status: 404 });
}
