import { categoryDrawing, type Shape } from "@/lib/drawings";

const FILL = { pine: "fill-pine", highland: "fill-highland", sage: "fill-sage", mint: "fill-mint", white: "fill-white" } as const;

/** One of MarkX's own drawings (`lib/drawings.ts`): decoration only, always
 * beside words that say the same. */
export function Drawing({ shapes, viewBox, className }: { shapes: readonly Shape[]; viewBox: string; className: string }) {
  return (
    <svg aria-hidden="true" viewBox={viewBox} className={className}>
      {shapes.map(([colour, d]) => <path key={d} className={FILL[colour]} d={d} />)}
    </svg>
  );
}

/** A category's picture in its round light green frame. `slugs`: its own link
 * name first, then that of the category it sits in. */
export function CategoryPicture({ slugs, className = "h-16 w-16" }: { slugs: string[]; className?: string }) {
  return (
    <span className={`flex shrink-0 items-center justify-center rounded-full bg-mint ${className}`}>
      <Drawing shapes={categoryDrawing(...slugs)} viewBox="0 0 64 64" className="h-3/5 w-3/5" />
    </span>
  );
}
