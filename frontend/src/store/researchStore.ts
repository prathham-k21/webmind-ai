import { create } from "zustand";

import type { CitationItem, CitationValidation, LLMMetadata, RetrievalMetadata } from "../types/research";

export interface ConversationTurnEntry {
  id: string;
  question: string;
  answer: string;
  streaming: boolean;
  insufficientEvidence: boolean;
  insufficientEvidenceReason: string | null;
  citations: CitationItem[];
  citationsValidated: boolean;
  citationValidation: CitationValidation | null;
  retrievalMetadata: RetrievalMetadata | null;
  llmMetadata: LLMMetadata | null;
  turnNumber: number;
  error: string | null;
}

interface ResearchState {
  selectedWorkspaceId: string | null;
  selectedProjectId: string | null;
  selectedDocumentId: string | null;
  conversationId: string | null;
  conversationTurnCount: number;
  maxTurns: number;
  conversationExhausted: boolean;
  turns: ConversationTurnEntry[];
  selectedCitation: CitationItem | null;
  setSelectedWorkspaceId: (workspaceId: string | null) => void;
  setSelectedProjectId: (projectId: string | null) => void;
  setSelectedDocumentId: (documentId: string | null) => void;
  setSelectedCitation: (citation: CitationItem | null) => void;
  resetConversation: () => void;
  setConversationExhausted: (exhausted: boolean, maxTurns?: number) => void;
  addTurn: (entry: ConversationTurnEntry) => void;
  updateTurn: (id: string, patch: Partial<ConversationTurnEntry>) => void;
  setConversationMeta: (meta: {
    conversationId: string;
    turnNumber: number;
    maxTurns?: number;
  }) => void;
}

export const useResearchStore = create<ResearchState>((set) => ({
  selectedWorkspaceId: null,
  selectedProjectId: null,
  selectedDocumentId: null,
  conversationId: null,
  conversationTurnCount: 0,
  maxTurns: 4,
  conversationExhausted: false,
  turns: [],
  selectedCitation: null,

  setSelectedWorkspaceId: (workspaceId) =>
    set((state) => {
      if (state.selectedWorkspaceId === workspaceId) {
        return state;
      }
      return {
        selectedWorkspaceId: workspaceId,
        selectedProjectId: null,
        selectedDocumentId: null,
        conversationId: null,
        conversationTurnCount: 0,
        conversationExhausted: false,
        turns: [],
        selectedCitation: null,
      };
    }),

  setSelectedProjectId: (projectId) =>
    set((state) => {
      if (state.selectedProjectId === projectId) {
        return state;
      }
      return {
        selectedProjectId: projectId,
        selectedDocumentId: null,
        conversationId: null,
        conversationTurnCount: 0,
        conversationExhausted: false,
        turns: [],
        selectedCitation: null,
      };
    }),

  setSelectedDocumentId: (documentId) => set({ selectedDocumentId: documentId }),
  setSelectedCitation: (citation) => set({ selectedCitation: citation }),

  resetConversation: () =>
    set({
      conversationId: null,
      conversationTurnCount: 0,
      conversationExhausted: false,
      turns: [],
      selectedCitation: null,
    }),

  setConversationExhausted: (exhausted, maxTurns) =>
    set((state) => ({
      conversationExhausted: exhausted,
      maxTurns: maxTurns ?? state.maxTurns,
    })),

  addTurn: (entry) => set((state) => ({ turns: [...state.turns, entry] })),

  updateTurn: (id, patch) =>
    set((state) => ({
      turns: state.turns.map((item) => (item.id === id ? { ...item, ...patch } : item)),
    })),

  setConversationMeta: ({ conversationId, turnNumber, maxTurns }) =>
    set((state) => {
      const limit = maxTurns ?? state.maxTurns;
      return {
        conversationId,
        conversationTurnCount: turnNumber,
        maxTurns: limit,
        conversationExhausted: turnNumber >= limit,
      };
    }),
}));
