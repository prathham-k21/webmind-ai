import { Fragment } from "react";

import type { CitationItem } from "../types/research";

interface CitationTextProps {
  text: string;
  citations: CitationItem[];
  activeCitationId?: number | null;
  onSelectCitation?: (citation: CitationItem) => void;
  interactive?: boolean;
}

const CITATION_TOKEN_RE = /(\[\d+\])/g;

export function CitationText({
  text,
  citations,
  activeCitationId = null,
  onSelectCitation,
  interactive = true,
}: CitationTextProps) {
  const byId = new Map(citations.map((item) => [item.citation_id, item]));
  const parts = text.split(CITATION_TOKEN_RE);

  return (
    <span className="whitespace-pre-wrap leading-relaxed">
      {parts.map((part, index) => {
        const match = /^\[(\d+)\]$/.exec(part);
        if (!match) {
          return <Fragment key={index}>{part}</Fragment>;
        }
        const id = Number(match[1]);
        const target = byId.get(id);
        if (!interactive || !target) {
          return (
            <span
              key={index}
              className="mx-0.5 inline-flex items-center rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] text-slate-300"
            >
              [{id}]
            </span>
          );
        }

        const isActive = activeCitationId === id;
        return (
          <button
            key={index}
            type="button"
            aria-label={`Inspect citation ${id}`}
            onClick={() => onSelectCitation?.(target)}
            className={`mx-0.5 inline-flex items-center rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold transition ${
              isActive
                ? "bg-indigo-500 text-white"
                : "border border-indigo-500/40 bg-indigo-950/60 text-indigo-300 hover:bg-indigo-600 hover:text-white"
            }`}
          >
            [{id}]
          </button>
        );
      })}
    </span>
  );
}
