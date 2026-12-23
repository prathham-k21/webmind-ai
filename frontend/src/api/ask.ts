import { env } from "../config/env";
import { useAuthStore } from "../store/authStore";
import type {
  AskRequest,
  AskResponse,
  AskStreamChunkEvent,
  AskStreamErrorEvent,
  AskStreamFinalEvent,
  AskStreamStartEvent,
  ConversationDetail,
} from "../types/research";
import { ApiClientError, apiRequest } from "./client";

export function askQuestion(payload: AskRequest): Promise<AskResponse> {
  return apiRequest<AskResponse>("/api/v1/ask", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getLatestConversation(
  workspaceId: string,
  projectId: string,
): Promise<ConversationDetail | null> {
  const qs = new URLSearchParams({ workspace_id: workspaceId, project_id: projectId });
  return apiRequest<ConversationDetail | null>(`/api/v1/ask/conversations/latest?${qs.toString()}`);
}

export function getConversation(
  conversationId: string,
  workspaceId: string,
  projectId: string,
): Promise<ConversationDetail> {
  const qs = new URLSearchParams({ workspace_id: workspaceId, project_id: projectId });
  return apiRequest<ConversationDetail>(
    `/api/v1/ask/conversations/${encodeURIComponent(conversationId)}?${qs.toString()}`,
  );
}

export interface AskStreamHandlers {
  onStart?: (event: AskStreamStartEvent) => void;
  onChunk?: (event: AskStreamChunkEvent) => void;
  onFinal?: (event: AskStreamFinalEvent) => void;
  onError?: (event: AskStreamErrorEvent) => void;
  signal?: AbortSignal;
}

function parseSseBlock(block: string): { event: string; data: string } | null {
  const lines = block.split(/\r?\n/);
  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (!line || line.startsWith(":")) {
      continue;
    }
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }

  if (dataLines.length === 0) {
    return null;
  }
  return { event: eventName, data: dataLines.join("\n") };
}

export async function streamAskQuestion(
  payload: AskRequest,
  handlers: AskStreamHandlers,
): Promise<void> {
  const url = `${env.apiBaseUrl}/api/v1/ask/stream`;
  const token = useAuthStore.getState().token;

  const headers: Record<string, string> = {
    Accept: "text/event-stream",
    "Content-Type": "application/json",
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(url, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
    signal: handlers.signal,
  });

  if (response.status === 401 && token) {
    useAuthStore.getState().clearSession();
  }

  if (!response.ok) {
    let message = `Request failed with status ${response.status}`;
    try {
      const errorBody = (await response.json()) as { error?: { message?: string } };
      if (errorBody.error?.message) {
        message = errorBody.error.message;
      }
    } catch {
      // Non-JSON error body fallback.
    }
    throw new ApiClientError(message, response.status);
  }

  if (!response.body) {
    throw new Error("Streaming response body is unavailable.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let receivedTerminal = false;

  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }

    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split(/\r?\n\r?\n/);
    buffer = frames.pop() ?? "";

    for (const frame of frames) {
      const parsed = parseSseBlock(frame);
      if (!parsed) {
        continue;
      }

      if (parsed.event === "start") {
        handlers.onStart?.(JSON.parse(parsed.data) as AskStreamStartEvent);
      } else if (parsed.event === "chunk") {
        handlers.onChunk?.(JSON.parse(parsed.data) as AskStreamChunkEvent);
      } else if (parsed.event === "final") {
        receivedTerminal = true;
        handlers.onFinal?.(JSON.parse(parsed.data) as AskStreamFinalEvent);
      } else if (parsed.event === "error") {
        receivedTerminal = true;
        const errPayload = JSON.parse(parsed.data) as AskStreamErrorEvent;
        handlers.onError?.(errPayload);
        throw new Error(errPayload.message || "Streaming generation failed.");
      }
    }
  }

  if (buffer.trim()) {
    const parsed = parseSseBlock(buffer);
    if (parsed?.event === "final") {
      receivedTerminal = true;
      handlers.onFinal?.(JSON.parse(parsed.data) as AskStreamFinalEvent);
    } else if (parsed?.event === "error") {
      receivedTerminal = true;
      const errPayload = JSON.parse(parsed.data) as AskStreamErrorEvent;
      handlers.onError?.(errPayload);
      throw new Error(errPayload.message || "Streaming generation failed.");
    }
  }

  if (!receivedTerminal) {
    throw new Error("Stream ended unexpectedly before citation validation completed.");
  }
}
