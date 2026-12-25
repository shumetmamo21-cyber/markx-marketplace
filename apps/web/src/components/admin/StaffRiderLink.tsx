"use client";

import { useState } from "react";

import { browserApi, errorCode } from "@/lib/api/browser";
import { apiErrorText } from "@/lib/i18n";
import type { PassOnWords } from "@/lib/rider-words";
import { BUTTON_QUIET } from "@/lib/ui";

import { ProblemNotice } from "../Resilience";
import { type Link, PassOn } from "../seller/RiderLink";

/** For staff who sent a parcel and pass its link on themselves (D-161): shown when they ask,
 * and written down. The shop has the same link and is the one that ends it. */
export function StaffRiderLink({ partId, phone, t }: { partId: string; phone: string | null; t: PassOnWords }) {
  const r = t.riderLink;
  const [busy, setBusy] = useState(false);
  const [link, setLink] = useState<Link | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const show = async () => {
    setBusy(true);
    setProblem(null);
    const { data, error } = await browserApi.POST("/api/v1/admin/orders/seller-orders/{seller_order_id}/rider-link", { params: { path: { seller_order_id: partId } } });
    setBusy(false);
    if (data) setLink(data);
    else setProblem(errorCode(error));
  };
  return (
    <div className="space-y-2" data-staff-rider-link="">
      {link ? (
        <div role="status" className="space-y-2">
          <p className="font-semibold">{link.state === "open" ? r.title : r.staffNone}</p>
          <PassOn link={link} phone={phone} t={t} />
        </div>
      ) : <button type="button" disabled={busy} onClick={() => void show()} className={BUTTON_QUIET}>{r.staffShow}</button>}
      {problem ? <ProblemNotice code={problem} text={apiErrorText(t, problem)} retry={() => void show()} busy={busy} /> : null}
    </div>
  );
}
