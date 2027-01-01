/** As Google asks for it (D-205): its own sign in its own colours, on white, beside the words. */
export const GOOGLE_LOOK = "inline-flex min-h-12 w-full items-center justify-center gap-3 rounded-card border border-slate bg-white px-4 py-1.5 font-semibold disabled:opacity-60";

export function GoogleSign() {
  // eslint-disable-next-line @next/next/no-img-element -- a small drawing of our own site
  return <img src="/google.svg" alt="" width={20} height={20} className="shrink-0" />;
}
