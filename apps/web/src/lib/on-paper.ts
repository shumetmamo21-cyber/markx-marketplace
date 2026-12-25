/** A page of MarkX's rules on paper (D-153): A4, without the bars around it, headings with
 * the words they stand over. On those pages only, not in the site's own styles. */
export const ON_A4 = `@media print {
  @page { size: A4; margin: 18mm 16mm; }
  body { font-size: 10.5pt; line-height: 1.45; }
  body > * > header, footer, nav, aside, [data-screen] { display: none !important; }
  main, main > * { max-width: none !important; padding: 0 !important; margin: 0 !important; display: block !important; }
  div:has(> main) { display: block !important; max-width: none !important; padding: 0 !important; }
  h2 { break-after: avoid; }
  li, p { orphans: 3; widows: 3; }
  mark { border: 0.3mm solid; }
  [data-new-sheet] { break-before: page; }
}
@media screen { [data-paper] { display: none; } }`;
