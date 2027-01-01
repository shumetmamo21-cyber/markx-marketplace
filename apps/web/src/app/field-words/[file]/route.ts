// The words that stand at a field (D-211, `lib/at-the-field.ts`), in one language.
import { fieldWords } from "@/lib/at-the-field-words";
import { isLocale, LOCALES } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";

export const dynamic = "force-static";
export const generateStaticParams = () => LOCALES.map((lang) => ({ file: `${lang}.json` }));

export async function GET(_: Request, { params }: RouteContext<"/field-words/[file]">): Promise<Response> {
  const [lang, ends] = (await params).file.split(".");
  if (!lang || !isLocale(lang) || ends !== "json") return new Response("", { status: 404 });
  return Response.json(fieldWords(await getMessages(lang)), { headers: { "Cache-Control": "public, max-age=600" } });
}
