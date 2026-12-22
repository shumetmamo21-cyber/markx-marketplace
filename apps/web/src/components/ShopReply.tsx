/** What the shop answered to a review, set apart from the buyer's words. */
export function ShopReply({ label, words }: { label: string; words: string }) {
  return (
    <div className="rounded-card border-l-4 border-highland bg-mint p-3 text-sm">
      <p className="font-semibold">{label}</p>
      <p className="whitespace-pre-line break-words">{words}</p>
    </div>
  );
}
