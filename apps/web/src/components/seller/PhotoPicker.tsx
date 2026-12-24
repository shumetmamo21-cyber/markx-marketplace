"use client";

import { useEffect, useRef, useState } from "react";

import { fill, type Messages } from "@/lib/i18n";
import { PLUS } from "@/lib/icons";
import { moveItem } from "@/lib/photo-order";
import { shrinkPhoto } from "@/lib/shrink-photo";
import { BUTTON_QUIET } from "@/lib/ui";

import { Icon } from "../Icon";

export type Photo = { id: number; file: File; url: string };

// The photos of a new product, small and in their order, as soon as they are chosen
// (D-147). The first is the one buyers see in lists; any of them can be made the first,
// and each can be taken out. Choosing again adds to them: a phone's camera gives one at a
// time. Each is made smaller at once (D-107), so that many of them do not fill a small
// phone, and what stands here is what is sent. What a button did is read out, and the
// keyboard stands on those words, because the button itself has moved or gone.
export function PhotoPicker({ photos, onChange, onReading, most, t }: { photos: Photo[]; onChange: (change: (photos: Photo[]) => Photo[]) => void; onReading: (reading: boolean) => void; most: number | undefined; t: Pick<Messages, "listings"> }) {
  const l = t.listings;
  const [said, setSaid] = useState("");
  const [waiting, setWaiting] = useState(0);
  const line = useRef<HTMLParagraphElement>(null);
  const next = useRef(0);
  const shown = useRef(photos);
  useEffect(() => {
    shown.current = photos;
  }, [photos]);
  // The pictures are let go with the page.
  useEffect(() => () => shown.current.forEach((photo) => URL.revokeObjectURL(photo.url)), []);

  const add = async (chosen: File[]) => {
    // Without the rule (its answer did not come) MarkX itself refuses what is too many.
    const files = chosen.slice(0, most === undefined ? undefined : Math.max(0, most - photos.length));
    onReading(true);
    setWaiting(files.length);
    // One after another: together they would need a small phone's whole memory.
    for (const file of files) {
      const small = await shrinkPhoto(file);
      const photo = { id: next.current++, file: small, url: URL.createObjectURL(small) };
      onChange((now) => [...now, photo]);
      setWaiting((count) => count - 1);
    }
    onReading(false);
    const chosenNow = fill(l.photosChosen, { count: photos.length + files.length, max: most ?? "–" });
    setSaid(chosen.length > files.length ? `${chosenNow} ${fill(l.photosTooMany, { max: most ?? "–" })}` : chosenNow);
  };
  const change = (words: string, how: (photos: Photo[]) => Photo[]) => {
    onChange(how);
    setSaid(words);
    line.current?.focus();
  };

  return (
    <div className="space-y-3">
      {/* The browser's own "no file chosen" would stand beside photos that are chosen. */}
      <label className={`${BUTTON_QUIET} relative cursor-pointer has-disabled:opacity-60 has-focus-visible:outline-3 has-focus-visible:outline-pine has-focus-visible:outline-offset-2`}>
        <Icon d={PLUS} />
        {photos.length ? l.photosMore : l.photosChoose}
        <input
          name="photos"
          type="file"
          accept="image/jpeg,image/png,image/webp"
          multiple
          required={!photos.length}
          disabled={waiting > 0 || (most !== undefined && photos.length >= most)}
          onChange={(event) => {
            const chosen = [...(event.target.files ?? [])];
            event.target.value = ""; // the same one may be chosen again after it was taken out
            if (chosen.length) void add(chosen);
          }}
          className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
        />
      </label>
      <p className="text-sm text-slate">{l.photosHint}</p>
      <p ref={line} role="status" tabIndex={-1} className={said || waiting ? "font-semibold" : "sr-only"}>{waiting ? l.photosReading : said}</p>
      {photos.length ? (
        <ol className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {photos.map((photo, index) => {
            const name = fill(l.photoNumber, { number: index + 1 });
            return (
              <li key={photo.id} className={`min-w-0 space-y-2 rounded-card border bg-white p-2 ${index ? "border-line" : "border-highland"}`}>
                {/* eslint-disable-next-line @next/next/no-img-element -- a picture on this phone, not sent yet */}
                <img src={photo.url} alt={name} className="aspect-square w-full rounded-card bg-mist object-contain" />
                <p className={`text-sm font-semibold ${index ? "" : "text-highland"}`}>{index ? name : l.photoFirst}</p>
                {index ? (
                  <button type="button" onClick={() => change(l.photoFirstDone, (now) => moveItem(now, index, 0))} className={`${BUTTON_QUIET} w-full text-sm`}>
                    {l.photoMakeFirst}<span className="sr-only"> ({name})</span>
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={() => {
                    URL.revokeObjectURL(photo.url);
                    change(fill(l.photoOutDone, { count: photos.length - 1 }), (now) => now.filter((one) => one.id !== photo.id));
                  }}
                  className={`${BUTTON_QUIET} w-full text-sm`}
                >
                  {l.photoOut}<span className="sr-only"> ({name})</span>
                </button>
              </li>
            );
          })}
        </ol>
      ) : null}
    </div>
  );
}
