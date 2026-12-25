"use client";

import { ownPaper } from "@/lib/papers";

import { PaperPhoto, type PhotoWords } from "../PaperPhoto";

/** One of the shop's own papers, opened on its page. */
export function OwnPaper({ sellerId, documentId, name, open, t }: { sellerId: string; documentId: string; name: string; open: string; t: PhotoWords }) {
  return <PaperPhoto name={name} open={open} link={() => ownPaper(sellerId, documentId)} t={t} />;
}
