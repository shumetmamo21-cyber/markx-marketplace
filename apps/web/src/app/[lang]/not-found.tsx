import { PageNotFound } from "@/components/PageNotFound";

// A page of a shop's own area or the staff's that is not there. The buyers'
// pages have theirs, inside the header and footer.
export default function NotFound() {
  return (
    <main id="main" className="px-4 py-10">
      <PageNotFound />
    </main>
  );
}
