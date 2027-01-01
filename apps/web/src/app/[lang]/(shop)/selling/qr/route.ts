import { FILE } from "@/lib/brand";
import { linkForShops, siteForShops } from "@/lib/for-shops";
import { isLocale } from "@/lib/i18n";
import { qrFile } from "@/lib/qr-file";
import { getInsideTelegram } from "@/lib/session";
import { publicOrigin } from "@/lib/share";
import { messagesFor } from "@/lib/share-data";

// The QR code for shop owners (D-211), for the staff's page: what it opens, everybody may open.
export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: RouteContext<"/[lang]/selling/qr">) {
  const { lang } = await params;
  const origin = publicOrigin(process.env);
  if (!isLocale(lang) || !origin) return new Response(null, { status: 404 });
  const asked = new URL(request.url).searchParams;
  const link = asked.get("on") === "site" ? siteForShops(origin, lang) : linkForShops(origin, lang, (await getInsideTelegram())?.bot);
  return qrFile(link, messagesFor(lang).forShops.qrAlt, `${FILE}-shops-${lang}-qr.svg`, asked.get("download") === "1");
}
