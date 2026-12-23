import { useEffect, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import {
  askQuestion,
  getConversation,
  getLatestConversation,
  streamAskQuestion,
} from "../api/ask";
import { listSources } from "../api/sources";
import { AppShell } from "../components/AppShell";
import { CitationInspector, formatPdfPageLabel } from "../components/CitationInspector";
import { CitationText } from "../components/CitationText";
import { useResearchContext } from "../hooks/useResearchContext";
import { useResearchStore, type ConversationTurnEntry } from "../store/researchStore";
import type { ConversationMessage } from "../types/research";

function convStorageKey(projectId: string): string {
  return `webmind.activeConv.${projectId}`;
}

function buildTurnsFromMessages(messages: ConversationMessage[]): ConversationTurnEntry[] {
  const byTurn = new Map<
    number,
    { question?: string; answer?: string; insufficient?: boolean; id?: string }
  >();
  for (const msg of messages) {
    const slot = byTurn.get(msg.turn_number) ?? {};
    if (msg.role === "user") {
      slot.question = msg.content;
      slot.id = msg.id;
    } else {
      slot.answer = msg.content;
      slot.insufficient = msg.insufficient_evidence;
    }
    byTurn.set(msg.turn_number, slot);
  }
  return Array.from(byTurn.entries())
    .sort((a, b) => a[0] - b[0])
    .map(([turnNumber, slot]) => ({
      id: slot.id ?? `persisted-turn-${turnNumber}`,
      question: slot.question ?? "",
      answer: slot.answer ?? "",
      streaming: false,
      insufficientEvidence: Boolean(slot.insufficient),
      insufficientEvidenceReason: null,
      citations: [],
      citationsValidated: true,
      citationValidation: null,
      retrievalMetadata: null,
      llmMetadata: null,
      turnNumber,
      error: null,
    }));
}

export function ResearchAssistantPage() {
  const { selectedWorkspaceId, selectedProjectId, currentWorkspace, currentProject } =
    useResearchContext();

  const conversationId = useResearchStore((state) => state.conversationId);
  const conversationTurnCount = useResearchStore((state) => state.conversationTurnCount);
  const turns = useResearchStore((state) => state.turns);
  const selectedCitation = useResearchStore((state) => state.selectedCitation);
  const setSelectedCitation = useResearchStore((state) => state.setSelectedCitation);
  const resetConversation = useResearchStore((state) => state.resetConversation);
  const addTurn = useResearchStore((state) => state.addTurn);
  const updateTurn = useResearchStore((state) => state.updateTurn);
  const setConversationMeta = useResearchStore((state) => state.setConversationMeta);
  const hydrateConversation = useResearchStore((state) => state.hydrateConversation);

  const [question, setQuestion] = useState("");
  const [selectedSourceIds, setSelectedSourceIds] = useState<string[]>([]);
  const [useStreaming, setUseStreaming] = useState(true);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const sourcesQuery = useQuery({
    queryKey: ["sources", selectedProjectId],
    queryFn: () => listSources(selectedProjectId!),
    enabled: Boolean(selectedProjectId),
  });

  // Restore persisted conversation turns after browser reload cleanly
  useEffect(() => {
    if (!selectedWorkspaceId || !selectedProjectId) {
      return;
    }
    if (turns.length > 0) {
      return;
    }
    const stored = window.sessionStorage.getItem(convStorageKey(selectedProjectId));
    if (stored === "new") {
      return;
    }

    let cancelled = false;
    async function restore() {
      try {
        const detail =
          stored && stored !== "new"
            ? await getConversation(stored, selectedWorkspaceId!, selectedProjectId!)
            : await getLatestConversation(selectedWorkspaceId!, selectedProjectId!);
        if (!cancelled && detail && detail.messages.length > 0) {
          window.sessionStorage.setItem(convStorageKey(selectedProjectId!), detail.id);
          hydrateConversation({
            conversationId: detail.id,
            turnCount: detail.user_turn_count,
            turns: buildTurnsFromMessages(detail.messages),
          });
        }
      } catch {
        // Ignore stale or unauthenticated conversation restore gracefully.
      }
    }
    void restore();
    return () => {
      cancelled = true;
    };
  }, [selectedWorkspaceId, selectedProjectId, turns.length, hydrateConversation]);

  function handleNewConversation() {
    if (selectedProjectId) {
      window.sessionStorage.setItem(convStorageKey(selectedProjectId), "new");
    }
    resetConversation();
  }

  function toggleSourceFilter(sourceId: string) {
    setSelectedSourceIds((prev) =>
      prev.includes(sourceId) ? prev.filter((id) => id !== sourceId) : [...prev, sourceId],
    );
  }

  async function handleAsk(event: FormEvent) {
    event.preventDefault();
    if (!selectedWorkspaceId || !selectedProjectId) {
      return;
    }
    const trimmed = question.trim();
    if (!trimmed || isSubmitting) {
      return;
    }

    setSubmitError(null);
    setIsSubmitting(true);
    const localTurnId = `turn-${Date.now()}`;
    const optimisticTurnNum = conversationTurnCount + 1;

    addTurn({
      id: localTurnId,
      question: trimmed,
      answer: "",
      streaming: useStreaming,
      insufficientEvidence: false,
      insufficientEvidenceReason: null,
      citations: [],
      citationsValidated: false,
      citationValidation: null,
      retrievalMetadata: null,
      llmMetadata: null,
      turnNumber: optimisticTurnNum,
      error: null,
    });
    setQuestion("");

    const requestPayload = {
      workspace_id: selectedWorkspaceId,
      project_id: selectedProjectId,
      question: trimmed,
      conversation_id: conversationId,
      source_ids: selectedSourceIds.length > 0 ? selectedSourceIds : null,
    };

    try {
      if (useStreaming) {
        await streamAskQuestion(requestPayload, {
          onStart: (ev) => {
            updateTurn(localTurnId, { turnNumber: ev.turn_number });
          },
          onChunk: (ev) => {
            updateTurn(localTurnId, {
              answer: ev.accumulated_text,
              streaming: true,
              citationsValidated: false,
            });
          },
          onFinal: (ev) => {
            updateTurn(localTurnId, {
              answer: ev.answer,
              streaming: false,
              insufficientEvidence: ev.insufficient_evidence,
              insufficientEvidenceReason: ev.insufficient_evidence_reason,
              citations: ev.citations,
              citationsValidated: true,
              citationValidation: ev.citation_validation,
              retrievalMetadata: ev.retrieval_metadata,
              llmMetadata: ev.llm_metadata,
              turnNumber: ev.turn_number,
              error: null,
            });
            setConversationMeta({
              conversationId: ev.conversation_id,
              turnNumber: ev.turn_number,
            });
            if (selectedProjectId) {
              window.sessionStorage.setItem(convStorageKey(selectedProjectId), ev.conversation_id);
            }
            if (ev.citations.length > 0) {
              setSelectedCitation(ev.citations[0]);
            }
          },
          onError: (ev) => {
            updateTurn(localTurnId, {
              streaming: false,
              citationsValidated: false,
              error: ev.message,
            });
          },
        });
      } else {
        const res = await askQuestion(requestPayload);
        updateTurn(localTurnId, {
          answer: res.answer,
          streaming: false,
          insufficientEvidence: res.insufficient_evidence,
          insufficientEvidenceReason: res.insufficient_evidence_reason,
          citations: res.citations,
          citationsValidated: true,
          citationValidation: res.citation_validation,
          retrievalMetadata: res.retrieval_metadata,
          llmMetadata: res.llm_metadata,
          turnNumber: res.turn_number,
          error: null,
        });
        setConversationMeta({
          conversationId: res.conversation_id,
          turnNumber: res.turn_number,
        });
        if (selectedProjectId) {
          window.sessionStorage.setItem(convStorageKey(selectedProjectId), res.conversation_id);
        }
        if (res.citations.length > 0) {
          setSelectedCitation(res.citations[0]);
        }
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to answer research question.";
      updateTurn(localTurnId, {
        streaming: false,
        citationsValidated: false,
        error: msg,
      });
      setSubmitError(msg);
    } finally {
      setIsSubmitting(false);
    }
  }

  const allTurnCitations = turns.flatMap((t) => t.citations);

  return (
    <AppShell>
      <div className="space-y-6">
        <section className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
          <div>
            <h1 className="text-lg font-semibold text-white">Research Assistant</h1>
            <p className="mt-1 text-xs text-slate-400">
              Grounded answers over indexed HTML &amp; PDF passages for{" "}
              <span className="font-medium text-slate-200">
                {currentWorkspace?.name ?? "No workspace"} / {currentProject?.name ?? "No project"}
              </span>
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-xs">
            <span className="rounded-full border border-slate-700 bg-slate-950 px-3 py-1 font-medium text-slate-300">
              {conversationTurnCount > 0
                ? `Active Conversation · Turn ${conversationTurnCount}`
                : "New Conversation"}
            </span>
            <button
              type="button"
              onClick={handleNewConversation}
              disabled={isSubmitting}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 font-medium text-slate-200 transition hover:border-indigo-500 hover:text-white disabled:opacity-50"
            >
              New Conversation
            </button>
          </div>
        </section>

        {!selectedWorkspaceId || !selectedProjectId ? (
          <div className="rounded-2xl border border-dashed border-slate-700 bg-slate-900/40 p-8 text-center">
            <p className="text-sm text-slate-300">
              Select or create a workspace and research project before asking research questions.
            </p>
            <Link
              to="/projects"
              className="mt-3 inline-block rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500"
            >
              Open Research Projects
            </Link>
          </div>
        ) : (
          <div className="grid gap-6 lg:grid-cols-12">
            <div className="space-y-4 lg:col-span-7">
              {sourcesQuery.data && sourcesQuery.data.length > 0 && (
                <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
                  <div className="flex items-center justify-between">
                    <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Filter by Indexed Sources (optional)
                    </p>
                    {selectedSourceIds.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setSelectedSourceIds([])}
                        className="text-xs text-indigo-400 hover:text-indigo-300"
                      >
                        Clear filter ({selectedSourceIds.length})
                      </button>
                    )}
                  </div>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {sourcesQuery.data.map((src) => {
                      const active = selectedSourceIds.includes(src.id);
                      return (
                        <button
                          key={src.id}
                          type="button"
                          onClick={() => toggleSourceFilter(src.id)}
                          className={`rounded-lg border px-2.5 py-1 text-xs transition ${
                            active
                              ? "border-indigo-500 bg-indigo-600/20 text-indigo-200"
                              : "border-slate-800 bg-slate-950/70 text-slate-400 hover:border-slate-700"
                          }`}
                        >
                          {src.canonical_url}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              <div className="space-y-4">
                {turns.length === 0 && (
                  <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-6 text-sm text-slate-400">
                    Ask a question about your project&apos;s crawled websites and PDFs. Answers cite
                    retrieved passages inline (for example <span className="font-mono">[1]</span>) and
                    preserve conversation context across follow-up questions.
                  </div>
                )}

                {turns.map((turn) => (
                  <article
                    key={turn.id}
                    className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/70 p-5"
                  >
                    <div className="flex items-center justify-between gap-2 border-b border-slate-800 pb-2">
                      <p className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
                        Turn {turn.turnNumber} Question
                      </p>
                      {turn.streaming ? (
                        <span className="rounded-full border border-indigo-500/40 bg-indigo-950/60 px-2.5 py-0.5 text-[11px] text-indigo-200">
                          Streaming (unvalidated draft)...
                        </span>
                      ) : turn.citationsValidated ? (
                        <span className="rounded-full border border-emerald-500/30 bg-emerald-950/40 px-2.5 py-0.5 text-[11px] text-emerald-300">
                          Citations Validated
                        </span>
                      ) : null}
                    </div>

                    <p className="text-sm font-medium text-white">{turn.question}</p>

                    {turn.streaming && (
                      <div className="rounded-lg border border-indigo-500/30 bg-indigo-950/30 px-3 py-2 text-xs text-indigo-200">
                        Generating answer from local Ollama. Inline citations are validated when
                        generation finishes.
                      </div>
                    )}

                    {turn.insufficientEvidence && (
                      <div
                        role="status"
                        className="rounded-xl border border-amber-500/40 bg-amber-950/40 px-3.5 py-2.5 text-xs text-amber-200"
                      >
                        <strong>Insufficient Evidence:</strong>{" "}
                        {turn.insufficientEvidenceReason
                          ? `No sufficient grounded passages matched (${turn.insufficientEvidenceReason}).`
                          : "No sufficient grounded passages were found for this query."}
                      </div>
                    )}

                    {turn.error && (
                      <div
                        role="alert"
                        className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-200"
                      >
                        {turn.error}
                      </div>
                    )}

                    {turn.answer && (
                      <div className="text-sm text-slate-200">
                        <CitationText
                          text={turn.answer}
                          citations={turn.citations}
                          activeCitationId={selectedCitation?.citation_id ?? null}
                          onSelectCitation={setSelectedCitation}
                          interactive={turn.citationsValidated && !turn.streaming}
                        />
                      </div>
                    )}

                    {turn.citationsValidated && turn.citations.length > 0 && (
                      <div className="space-y-2 border-t border-slate-800 pt-3">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                          <span>
                            Cited Sources ({turn.citations.length})
                            {turn.citationValidation
                              ? ` · Claims cited: ${turn.citationValidation.cited_claims}/${turn.citationValidation.total_claims}`
                              : ""}
                          </span>
                          {turn.citationValidation?.has_invalid_citations && (
                            <span className="text-amber-300">
                              Unsupported citation markers were stripped during validation.
                            </span>
                          )}
                        </div>

                        <div className="flex flex-wrap gap-2">
                          {turn.citations.map((cit) => {
                            const pageLabel = formatPdfPageLabel(
                              cit.page_number,
                              cit.page_numbers,
                            );
                            const active =
                              selectedCitation?.citation_id === cit.citation_id &&
                              selectedCitation?.chunk_id === cit.chunk_id;
                            return (
                              <button
                                key={`${cit.citation_id}-${cit.chunk_id}`}
                                type="button"
                                onClick={() => setSelectedCitation(cit)}
                                className={`rounded-lg border px-2.5 py-1 text-left text-xs transition ${
                                  active
                                    ? "border-indigo-500 bg-indigo-600/30 text-white"
                                    : "border-slate-800 bg-slate-950/70 text-slate-300 hover:border-indigo-500/50"
                                }`}
                              >
                                <span className="font-mono font-semibold text-indigo-300">
                                  [{cit.citation_id}]
                                </span>{" "}
                                {cit.title || cit.canonical_url}
                                {pageLabel ? ` · ${pageLabel}` : ""}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </article>
                ))}
              </div>

              {submitError && (
                <div
                  role="alert"
                  className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-xs text-rose-200"
                >
                  {submitError}
                </div>
              )}

              <form
                onSubmit={(e) => void handleAsk(e)}
                className="rounded-2xl border border-slate-800 bg-slate-900/80 p-4"
              >
                <label htmlFor="research-question-input" className="block text-xs font-medium text-slate-300">
                  Research Question
                </label>
                <textarea
                  id="research-question-input"
                  aria-label="Research Question"
                  rows={3}
                  disabled={isSubmitting}
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  placeholder="Ask a question grounded in this project's crawled pages, PDFs, or uploaded documents..."
                  className="mt-2 w-full rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none disabled:opacity-60"
                />
                <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                  <label className="flex items-center gap-2 text-xs text-slate-400">
                    <input
                      type="checkbox"
                      checked={useStreaming}
                      onChange={(e) => setUseStreaming(e.target.checked)}
                      className="rounded border-slate-600 bg-slate-950"
                    />
                    Stream response live (SSE)
                  </label>
                  <button
                    type="submit"
                    disabled={isSubmitting || !question.trim()}
                    className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {isSubmitting ? "Researching..." : "Ask Research Question"}
                  </button>
                </div>
              </form>
            </div>

            <div className="lg:col-span-5">
              <div className="lg:sticky lg:top-28">
                <CitationInspector
                  citation={selectedCitation}
                  allCitations={allTurnCitations}
                  onSelectCitation={setSelectedCitation}
                  onClose={() => setSelectedCitation(null)}
                />
              </div>
            </div>
          </div>
        )}
      </div>
    </AppShell>
  );
}
