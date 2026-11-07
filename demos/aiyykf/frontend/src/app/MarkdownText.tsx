import React from "react";

import { parseMarkdownBlocks } from "./markdown";

function InlineText({ text }: { text: string }) {
  const parts = text.split(/\*\*(.+?)\*\*/g);
  if (parts.length === 1) {
    return <>{text}</>;
  }
  return (
    <>
      {parts.map((p, i) =>
        i % 2 === 1 ? <strong key={i}>{p}</strong> : <React.Fragment key={i}>{p}</React.Fragment>
      )}
    </>
  );
}

/** Renders corpus snippet markdown (headings/quotes/lists/tables) as real
 * elements — pipe characters and hash markers never leak as raw text. */
export function MarkdownText({ text }: { text: string }) {
  const blocks = parseMarkdownBlocks(text || "");
  return (
    <div className="md">
      {blocks.map((b, i) => {
        switch (b.kind) {
          case "heading":
            return (
              <div key={i} className={b.level <= 2 ? "md-h2" : "md-h3"}>
                <InlineText text={b.text} />
              </div>
            );
          case "quote":
            return (
              <blockquote key={i} className="md-quote">
                {b.lines.map((l, j) => (
                  <div key={j}>
                    <InlineText text={l} />
                  </div>
                ))}
              </blockquote>
            );
          case "list":
            return (
              <ul key={i} className="md-list">
                {b.items.map((it, j) => (
                  <li key={j}>
                    <InlineText text={it} />
                  </li>
                ))}
              </ul>
            );
          case "table":
            return (
              <div key={i} className="md-table-wrap">
                <table>
                  {b.header.length ? (
                    <thead>
                      <tr>
                        {b.header.map((h, j) => (
                          <th key={j}>{h}</th>
                        ))}
                      </tr>
                    </thead>
                  ) : null}
                  <tbody>
                    {b.rows.map((r, j) => (
                      <tr key={j}>
                        {r.map((c, k) => (
                          <td key={k}>
                            <InlineText text={c} />
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          default:
            return (
              <p key={i} className="md-p">
                <InlineText text={b.text} />
              </p>
            );
        }
      })}
    </div>
  );
}
