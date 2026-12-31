import Link from "next/link";
import { notFound } from "next/navigation";

import { More } from "@/components/More";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { askedMore } from "@/lib/more";
import { langOf } from "@/lib/words-lang";

const STATUSES = ["approved", "draft", "pending_review", "archived", "merged"] as const;

// Every product by its state (AD-02), each opening its own page, and the
// approved products buyers cannot see for want of a photo (D-113).
/** So many at first, and with each "more" (D-193). */
const STEP = 200;

export default async function ProductsPage({ params, searchParams }: PageProps<"/[lang]/admin/products">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const query = await searchParams;
  const raw = query.status;
  const missingPhoto = query.missing_photo === "1";
  const status = STATUSES.find((s) => s === (Array.isArray(raw) ? raw[0] : raw)) ?? "approved";
  const many = askedMore(query.more, STEP);
  const t = await getMessages(lang);
  const api = await serverApi();
  const { data, response } = await api.GET("/api/v1/admin/catalog/products", { params: { query: missingPhoto ? { missing_photo: true, limit: many + 1, lang } : { status, limit: many + 1, lang } } });
  const a = t.admin;
  if (response.status === 403) return <p role="alert">{a.notAllowed}</p>;
  const rows = found({ data, response });
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-extrabold">{a.productsTitle}</h1>
        <Link href={`/${lang}/admin/products/new`} className="inline-flex min-h-12 items-center rounded-card bg-highland text-white px-5 font-bold">{a.productNew}</Link>
      </div>
      <ul className="flex flex-wrap gap-2">
        {STATUSES.map((s) => (
          <li key={s}>
            <Link href={`/${lang}/admin/products?status=${s}`} aria-current={!missingPhoto && s === status ? "page" : undefined} className={`inline-flex min-h-12 items-center rounded-full border px-4 font-semibold ${!missingPhoto && s === status ? "border-highland bg-highland text-white" : "border-line bg-white"}`}>
              {codeLabel(t, "productStatus", s)}
            </Link>
          </li>
        ))}
        <li>
          <Link href={`/${lang}/admin/products?missing_photo=1`} aria-current={missingPhoto ? "page" : undefined} className={`inline-flex min-h-12 items-center rounded-full border px-4 font-semibold ${missingPhoto ? "border-clay bg-clay text-white" : "border-clay bg-white text-clay"}`}>
            {a.missingPhotoTab}
          </Link>
        </li>
      </ul>
      {missingPhoto ? <p className="text-slate">{a.missingPhotoLead}</p> : null}
      {rows.length === 0 ? <p>{a.productsNone}</p> : null}
      <ul id="products" className="space-y-2">
        {rows.slice(0, many).map((product) => (
          <li key={product.id}>
            <Link href={`/${lang}/admin/products/${product.id}`} className="flex flex-wrap items-baseline justify-between gap-2 rounded-card border border-line bg-white p-3 hover:border-highland">
              <span className="min-w-0 font-semibold wrap-anywhere"><span lang={langOf(product.name, lang)}>{product.name}</span> <span className="text-sm font-normal text-slate">({product.slug})</span></span>
              {/* What it is, so that whoever looks through the suggestions need not open each (D-200). */}
              <span className="order-last w-full space-y-1 text-sm text-slate">
                <span className="block font-semibold">{product.category}</span>
                {product.description ? <span lang={langOf(product.description, lang)} className="line-clamp-2 wrap-anywhere">{product.description}</span> : null}
              </span>
              <span className="text-sm text-slate">{product.proposed_by_seller_id ? `${a.proposedByShop} · ` : ""}{fill(a.photoCount, { count: product.photo_count })} · {formatDateTime(product.created_at, lang)}</span>
            </Link>
          </li>
        ))}
      </ul>
      <More path={`/${lang}/admin/products`} query={missingPhoto ? { missing_photo: "1" } : { status }} list="products" shown={Math.min(rows.length, many)} many={many} step={STEP} there={rows.length > many} t={t} />
    </div>
  );
}
