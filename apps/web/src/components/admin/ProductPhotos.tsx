"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import type { components } from "@/lib/api/schema";
import { apiErrorText, fill, type Messages } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { moveItem } from "@/lib/photo-order";

import { ProblemNotice } from "../Resilience";
import { RemovePictureForm, UploadPictureForm } from "./StaffActions";

type Picture = components["schemas"]["ImageOut"];
type T = Pick<Messages, "admin" | "apiErrors" | "labels">;

const secondary = "min-h-12 rounded-card border border-highland px-4 font-semibold disabled:opacity-40";

// A product's catalogue photos on its staff page, usable on a phone (D-113):
// add one, move each up or down (the first is the one buyers see on cards,
// in the cart and in orders), and take one down with a reason. A product is
// approved and shown only with a photo; the API checks every step again.
export function ProductPhotos({ productId, pictures, mayEdit, t }: { productId: string; pictures: Picture[]; mayEdit: boolean; t: T }) {
  const router = useRouter();
  const a = t.admin;
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const shown = pictures.filter((picture) => picture.kind === "catalogue" && picture.status !== "removed");
  const text = { admin: a, apiErrors: t.apiErrors };

  const move = async (from: number, to: number) => {
    setBusy(true);
    setFailed(null);
    const { error } = await browserApi.PUT("/api/v1/admin/catalog/products/{product_id}/images/order", {
      params: { path: { product_id: productId } },
      body: { image_ids: moveItem(shown.map((picture) => picture.id), from, to) },
    });
    setBusy(false);
    if (error) return setFailed(errorCode(error));
    router.refresh();
  };

  return (
    <div className="space-y-3">
      <p className="text-sm text-slate">{a.photosLead}</p>
      {shown.length === 0 ? <p className="font-semibold text-clay">{a.photosNone}</p> : null}
      <ol className="grid gap-3 sm:grid-cols-2" data-product-photos="">
        {shown.map((picture, index) => (
          <li key={picture.id} className="space-y-2 rounded-card border border-line bg-white p-3" data-photo-id={picture.id}>
            <p className="font-semibold">{index === 0 ? a.photoFirst : fill(a.photoNumber, { number: index + 1 })} · {codeLabel(t, "imageStatus", picture.status)}</p>
            {picture.thumb_url ? (
              // eslint-disable-next-line @next/next/no-img-element -- served by the API, already sized by the worker
              <img src={picture.thumb_url} alt="" width={picture.width ?? undefined} height={picture.height ?? undefined} className="h-32 w-auto rounded-card border border-line object-contain" />
            ) : null}
            {picture.failure_reason ? <p className="text-sm font-semibold text-clay">{fill(a.pictureFailed, { reason: picture.failure_reason })}</p> : null}
            {mayEdit ? (
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={busy || index === 0} onClick={() => void move(index, index - 1)} className={secondary}>{a.photoMoveUp}</button>
                <button type="button" disabled={busy || index === shown.length - 1} onClick={() => void move(index, index + 1)} className={secondary}>{a.photoMoveDown}</button>
              </div>
            ) : null}
            {mayEdit ? <RemovePictureForm imageId={picture.id} t={text} /> : null}
          </li>
        ))}
      </ol>
      {failed ? <ProblemNotice code={failed} text={apiErrorText(t, failed)} retry={() => router.refresh()} busy={busy} className="text-sm font-semibold text-clay" /> : null}
      {mayEdit ? (
        <section aria-labelledby="photo-add" className="space-y-2">
          <h3 id="photo-add" className="font-bold">{a.uploadPicture}</h3>
          <UploadPictureForm productId={productId} t={text} />
        </section>
      ) : null}
    </div>
  );
}
