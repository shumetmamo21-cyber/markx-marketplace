import { headers } from "next/headers";
import { notFound } from "next/navigation";

import { PageNotFound } from "@/components/PageNotFound";
import { NOT_FOUND_HEADER } from "@/lib/pages";

// Every address that no other page has. Without this one, Next would answer
// with a bare English page of its own.
export default async function Missing() {
  if (!(await headers()).has(NOT_FOUND_HEADER)) notFound();
  return <PageNotFound />;
}
