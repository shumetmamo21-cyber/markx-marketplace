// A product's first photo beside its name in the cart, at checkout and in
// orders (D-113: a buyer always sees a photo). The API's small thumbnail
// (within 320 px and 30 KB, D-062), loaded lazily, in a fixed square so the
// words never move. Left out in lite mode, the buyer's own data-saving
// choice (C-12; D-107), and when an old order's product has no photo today.
export function ProductThumb({ url, lite = false, size = 64 }: { url: string | null | undefined; lite?: boolean; size?: number }) {
  if (!url || lite) return null;
  return (
    <span className="block shrink-0 overflow-hidden rounded-card border border-line bg-white" style={{ width: size, height: size }} data-product-thumb="">
      {/* eslint-disable-next-line @next/next/no-img-element -- the worker already made it small (D-062) */}
      <img src={url} alt="" width={size} height={size} loading="lazy" decoding="async" className="h-full w-full object-contain" />
    </span>
  );
}
