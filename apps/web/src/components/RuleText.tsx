import { blocks, type Piece } from "@/lib/rule-text";

function Words({ words }: { words: Piece[] }) {
  return words.map((piece, index) =>
    piece.as === "bold" ? <strong key={index}>{piece.text}</strong>
      : piece.as === "gap" ? <mark key={index} className="border-b-2 border-clay bg-mint font-semibold text-ink">{piece.text}</mark>
        : piece.text,
  );
}

/** One of MarkX's rules (D-153): on its page, in the staff's preview and on paper. */
export function RuleText({ body, id }: { body: string; id?: string }) {
  return (
    <div className="space-y-3">
      {blocks(body).map((block, index) =>
        block.kind === "list" ? (
          <ul key={index} className="list-disc space-y-1.5 pl-5">
            {block.items.map((words, item) => <li key={item}><Words words={words} /></li>)}
          </ul>
        ) : block.kind === "heading" ? (
          <h2 key={index} id={id ? `${id}-${index}` : undefined} className="pt-3 text-lg font-extrabold"><Words words={block.words} /></h2>
        ) : (
          <p key={index}><Words words={block.words} /></p>
        ),
      )}
    </div>
  );
}
