// One icon of the site's set (`lib/icons.ts`, D-123): `d` is its line. It is
// always decoration beside words, or its button or link has a name of its own.
export function Icon({ d, className = "h-5 w-5", solid = false }: { d: string; className?: string; solid?: boolean }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className={`shrink-0 ${className}`} fill={solid ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d={d} />
    </svg>
  );
}
