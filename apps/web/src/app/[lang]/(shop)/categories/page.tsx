import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { DeliverTo } from "@/components/DeliverTo";
import { CategoryPicture } from "@/components/Drawing";
import { EmptyState } from "@/components/EmptyState";
import { Icon } from "@/components/Icon";
import { PageLink } from "@/components/PageLink";
import { serverApi } from "@/lib/api/server";
import { myPlace } from "@/lib/here";
import { isLocale } from "@/lib/i18n";
import { NEXT } from "@/lib/icons";
import { publicPage } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { CARD } from "@/lib/ui";

export async function generateMetadata({ params }: PageProps<"/[lang]/categories">): Promise<Metadata> {
  const { lang } = await params;
  if (!isLocale(lang)) return {};
  const t = await getMessages(lang);
  return publicPage({ lang, t, path: "/categories", title: t.home.allCategories });
}

// Every category with its picture and what is inside it (D-123): where the
// phone's bottom bar leads, for people who look around rather than search.
export default async function CategoriesPage({ params }: PageProps<"/[lang]/categories">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const [t, api, mine] = await Promise.all([getMessages(lang), serverApi(), myPlace()]);
  const { data } = await api.GET("/api/v1/catalog/categories", { params: { query: { lang, goods_first: true } } });
  if (!data) throw new Error("the categories did not load");
  return (
    <div className="space-y-4">
      <DeliverTo place={mine} back={`/${lang}/categories`} lang={lang} t={t} />
      <h1 className="text-xl font-extrabold md:text-2xl">{t.home.allCategories}</h1>
      {data.length === 0 ? <EmptyState title={t.menu.categoriesNone} /> : null}
      <ul className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
        {data.map((category) => (
          <li key={category.id} className={`space-y-1 p-3 ${CARD}`}>
            <PageLink href={`/${lang}/c/${category.slug}`} className="flex flex-wrap items-center gap-3 font-bold hover:underline">
              <CategoryPicture slugs={[category.slug]} className="h-14 w-14" />
              {/* Below the picture where very large letters leave no room beside it. */}
              <span className="flex min-w-0 flex-1 basis-40 items-center gap-3">
                <span className="min-w-0 flex-1 wrap-anywhere">{category.name}</span>
                <Icon d={NEXT} className="h-5 w-5 text-slate" />
              </span>
            </PageLink>
            {category.children.length ? (
              <ul className="flex flex-wrap gap-x-4">
                {category.children.map((child) => (
                  <li key={child.id}>
                    <PageLink href={`/${lang}/c/${child.slug}`} className="inline-flex min-h-12 min-w-12 items-center text-sm text-slate wrap-anywhere hover:underline">{child.name}</PageLink>
                  </li>
                ))}
              </ul>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}
