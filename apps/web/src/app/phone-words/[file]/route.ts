// The words of what a page offers for its phone (D-203, `components/phone/PhoneLate.tsx`), in one
// language. The pages where it stands, the checkout among them, have no room to carry them.
import { isLocale, LOCALES } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { phoneWords } from "@/lib/phone/words";

export const dynamic = "force-static";
export const generateStaticParams = () => LOCALES.map((lang) => ({ file: `${lang}.json` }));

export async function GET(_: Request, { params }: RouteContext<"/phone-words/[file]">): Promise<Response> {
  const [lang, ends] = (await params).file.split(".");
  if (!lang || !isLocale(lang) || ends !== "json") return new Response("", { status: 404 });
  return Response.json(phoneWords(await getMessages(lang)), { headers: { "Cache-Control": "public, max-age=600" } });
}
