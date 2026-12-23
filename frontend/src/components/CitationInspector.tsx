import { useNavigate } from "react-router-dom";

import { useResearchStore } from "../store/researchStore";
import type { CitationItem } from "../types/research";

interface CitationInspectorProps {
  citation: CitationItem | null;
  allCitations?: CitationItem[];
  onSelectCitation?: (citation: CitationItem) => void;
  onClose?: () => void;
}

export function formatPdfPageLabel(
  pageNumber?: number | null,
  pageNumbers?: number[],
): string | null {
  if (pageNumbers && pageNumbers.length > 1) {
    return `Pages ${pageNumbers.join(", ")}`;
  }
  const single = pageNumbers?.[0] ?? pageNumber ?? null;
  return single ? `Page ${single}` : null;
}

export function CitationInspector({
  citation,
  allCitations = [],
  onSelectCitation,
  onClose,
}: CitationInspectorProps) {
  const navigate = useNavigate();
  const setSelectedDocumentId = useResearchStore((state) => state.setSelectedDocumentId);

  if (!citation) {
    return (
      <aside className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
          Citation Evidence Inspector
        </h2>
        <p className="mt-3 text-sm text-slate-400">
          Select an inline citation badge such as <span className="font-mono text-indigo-300">[1]</span> to
          inspect the retrieved passage excerpt, source URL, section heading, and PDF page reference.
        </p>
        {allCitations.length > 0 && (
          <div className="mt-4 space-y-2">
            <p className="text-xs font-medium text-slate-300">
              Citations in current view ({allCitations.length})
            </p>
            {allCitations.map((item) => {
              const pageLabel = formatPdfPageLabel(item.page_number, item.page_numbers);
              return (
                <button
                  key={`${item.citation_id}-${item.chunk_id}`}
                  type="button"
                  onClick={() => onSelectCitation?.(item)}
                  className="w-full rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2 text-left transition hover:border-indigo-500/50"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs font-semibold text-white">
                      [{item.citation_id}] {item.title || item.canonical_url}
                    </span>
                    {pageLabel && (
                      <span className="shrink-0 rounded bg-amber-950/60 px-1.5 py-0.5 text-[10px] font-medium text-amber-200">
                        {pageLabel}
                      </span>
                    )}
                  </div>
                  <p className="mt-1 truncate text-[11px] text-slate-400">{item.excerpt}</p>
                </button>
              );
            })}
          </div>
        )}
      </aside>
    );
  }

  const pageLabel = formatPdfPageLabel(citation.page_number, citation.page_numbers);
  const isPdf = Boolean(pageLabel) || citation.canonical_url.toLowerCase().includes(".pdf");
  const isHttpSource =
    citation.canonical_url.startsWith("http://") ||
    citation.canonical_url.startsWith("https://");

  return (
    <aside
      aria-label="Citation detail inspector"
      className="rounded-2xl border border-indigo-500/40 bg-slate-900/80 p-5"
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <span className="inline-flex items-center rounded bg-indigo-600 px-2 py-0.5 font-mono text-xs font-semibold text-white">
            Citation [{citation.citation_id}]
          </span>
          <span className="ml-2 inline-flex items-center rounded border border-slate-700 bg-slate-950 px-2 py-0.5 text-[11px] text-slate-300">
            {isPdf ? "PDF Document" : "Web Page"}
          </span>
          {pageLabel && (
            <span className="ml-2 inline-flex items-center rounded border border-amber-500/40 bg-amber-950/50 px-2 py-0.5 text-[11px] font-medium text-amber-200">
              {pageLabel}
            </span>
          )}
        </div>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            className="text-xs text-slate-400 hover:text-white"
          >
            Clear
          </button>
        )}
      </div>

      <h3 className="mt-3 text-base font-semibold text-white">
        {citation.title || "Indexed Source Passage"}
      </h3>

      {citation.section_heading && (
        <p className="mt-1 text-xs text-indigo-300">Section: {citation.section_heading}</p>
      )}

      {isHttpSource ? (
        <a
          href={citation.canonical_url}
          target="_blank"
          rel="noreferrer"
          className="mt-1.5 block break-all text-xs text-sky-400 underline decoration-sky-400/40 hover:text-sky-300"
        >
          {citation.canonical_url}
        </a>
      ) : (
        <p className="mt-1.5 break-all text-xs text-slate-400">
          Local PDF upload ({citation.canonical_url})
        </p>
      )}

      <blockquote className="mt-4 rounded-xl border border-slate-800 bg-slate-950/90 p-3.5 text-sm leading-relaxed text-slate-200">
        {citation.excerpt}
      </blockquote>

      <div className="mt-3 flex flex-wrap gap-3 text-[11px] text-slate-400">
        <span>Chunk #{citation.chunk_index}</span>
        <span>RRF: {citation.rrf_score.toFixed(4)}</span>
        {citation.dense_score !== null && <span>Dense: {citation.dense_score.toFixed(3)}</span>}
        {citation.bm25_score !== null && <span>BM25: {citation.bm25_score.toFixed(3)}</span>}
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-800 pt-3">
        <button
          type="button"
          onClick={() => {
            setSelectedDocumentId(citation.document_id);
            navigate("/sources");
          }}
          className="rounded-lg border border-indigo-500/40 bg-indigo-600/20 px-3 py-1.5 text-xs font-medium text-indigo-200 transition hover:bg-indigo-600/40"
        >
          Inspect Document in Sources
        </button>
        {isHttpSource && (
          <a
            href={citation.canonical_url}
            target="_blank"
            rel="noreferrer"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-300 transition hover:border-slate-500 hover:text-white"
          >
            Open Original Source
          </a>
        )}
      </div>
    </aside>
  );
}
