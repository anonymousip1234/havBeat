import { apiFetch } from "./client";
import { ApiError } from "./errors";
import type {
  AssistantBriefing,
  FactItem,
  InterpretationItem,
  SuggestionItem,
  ToolCallTrace,
} from "./types";

interface ConversationRead {
  id: string;
}

interface ChatAnswerOutput {
  answer: string;
  facts: FactItem[];
  interpretations: InterpretationItem[];
  suggestions: SuggestionItem[];
}

interface MessageRead {
  created_at: string;
  structured_output: ChatAnswerOutput | null;
}

interface MessageResponse {
  message: MessageRead;
  tool_calls: ToolCallTrace[];
}

/**
 * The dashboard's AI panel data: a fresh one-turn conversation, asking for a quick read of
 * the caller's current progress.
 *
 * Deliberately not cached against a reusable conversation — the dashboard just wants today's
 * briefing, and starting fresh each time keeps this call simple and side-effect-free from the
 * caller's point of view (`/api/bff/ai-briefing` is what actually caches/paces it via
 * TanStack Query's `staleTime`, see `useDashboardData`).
 */
export async function getDashboardBriefing(): Promise<AssistantBriefing> {
  const conversation = await apiFetch<ConversationRead>("/ai/conversations", {
    method: "POST",
    body: JSON.stringify({ title: "Dashboard briefing" }),
  });

  const response = await apiFetch<MessageResponse>(
    `/ai/conversations/${conversation.id}/messages`,
    {
      method: "POST",
      body: JSON.stringify({ content: "Give me a quick, honest briefing on my current progress." }),
    },
  );

  const structured = response.message.structured_output;
  if (!structured) {
    // The endpoint itself fails closed with 503 on a bad turn — this is a defensive
    // fallback for the unexpected case of a 2xx response with nothing usable in it.
    throw new ApiError({
      status: 502,
      code: "ai_unavailable",
      message: "The assistant did not return a usable answer.",
    });
  }

  return {
    answer: structured.answer,
    facts: structured.facts,
    interpretations: structured.interpretations,
    suggestions: structured.suggestions,
    tool_calls: response.tool_calls,
    generated_at: response.message.created_at,
  };
}
