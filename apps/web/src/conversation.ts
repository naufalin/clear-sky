export interface Message {
  id: number;
  role: "user" | "assistant";
  content: string;
}

interface Conversation {
  id: string;
  messages: Message[];
}

type ReplyEvent =
  | { type: "start"; run_id: string; conversation_id: string; message: Message }
  | { type: "delta"; run_id: string; text: string }
  | { type: "completed"; run_id: string; message: Message }
  | { type: "failed"; run_id: string };

export async function loadConversation(id: string, signal: AbortSignal): Promise<Conversation> {
  const response = await fetch(`/api/conversations/${encodeURIComponent(id)}`, { signal });
  if (!response.ok) {
    throw new Error(response.status === 404 ? "Conversation not found." : "Could not open the conversation.");
  }
  return response.json() as Promise<Conversation>;
}

export async function* streamReply(
  conversationId: string | null,
  content: string,
): AsyncGenerator<ReplyEvent> {
  const response = await fetch("/api/conversations/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({ conversation_id: conversationId, content }),
  });
  if (!response.ok || !response.body) {
    throw new Error(response.status === 409 ? "Wait for the current reply." : "Could not send the message.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffered = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffered += decoder.decode(value, { stream: true });
      const frames = buffered.split("\n\n");
      buffered = frames.pop() ?? "";
      for (const frame of frames) {
        if (frame.startsWith("data: ")) {
          yield JSON.parse(frame.slice(6)) as ReplyEvent;
        }
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
