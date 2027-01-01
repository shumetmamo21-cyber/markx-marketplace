import Link from "next/link";
import { notFound } from "next/navigation";

import { ChannelForm } from "@/components/admin/StaffActions";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDay } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { CARD, HEADING, LINK } from "@/lib/ui";

// Two shops bring posts of the same Telegram channel (D-210): whose goods and photos are they? Nothing more
// of it goes on sale before staff have decided about each.
export default async function ChannelsPage({ params }: PageProps<"/[lang]/admin/channels">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const answer = await (await serverApi()).GET("/api/v1/admin/brought-channels", {});
  if (answer.response.status === 403) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  const channels = found(answer);
  const c = t.channels;
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-extrabold">{c.title}</h1>
      <p className="max-w-prose text-slate">{c.lead}</p>
      {channels.length === 0 ? <p className="text-slate">{c.none}</p> : null}
      {channels.map((channel) => (
        <section key={channel.channel_id} aria-labelledby={`c${channel.channel_id}`} className={`${CARD} space-y-3 p-4`}>
          <h2 id={`c${channel.channel_id}`} className={`${HEADING} wrap-anywhere`}>{fill(c.channel, { title: channel.title || channel.name || channel.channel_id })}</h2>
          {channel.name ? <a href={`https://t.me/${channel.name}`} target="_blank" rel="noopener noreferrer" className={LINK}>{c.open}</a> : null}
          <ul className="space-y-3">
            {channel.shops.map((shop) => (
              <li key={shop.seller_id} className="space-y-2 border-t border-line pt-3">
                <p className="font-semibold wrap-anywhere">{shop.shop} · {c[`state_${shop.state}`]}</p>
                <p className="text-sm text-slate">{[fill(c.shopSince, { day: formatDay(shop.shop_since, lang) }), fill(c.brought, { day: formatDay(shop.brought_at, lang) }), fill(c.drafts, { n: shop.drafts }), fill(c.listed, { n: shop.listed })].join(" · ")}</p>
                <Link href={`/${lang}/admin/sellers/${shop.seller_id}`} className={LINK}>{c.look}<span className="sr-only"> ({shop.shop})</span></Link>
                {shop.state === "open" ? null : <ChannelForm channelId={channel.channel_id} sellerId={shop.seller_id} words={{ allow: c.allow, refuse: c.refuse, note: c.note }} t={{ admin: t.admin, apiErrors: t.apiErrors }} />}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
