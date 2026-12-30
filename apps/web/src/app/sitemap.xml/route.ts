import { asFile, asList, listedPages, xml } from "@/lib/sitemap";

export const dynamic = "force-dynamic";

/** Every page that everybody may open, each in both languages (D-141): all of them while they fit into
 * one file, and else the list of the files (D-193). */
export async function GET(): Promise<Response> {
  const { pages, files } = (await listedPages(1))!;
  return xml(files === 1 ? asFile(pages) : asList(files));
}
