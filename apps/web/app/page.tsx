"use client";

import { useEffect, useRef, useState } from "react";
import { streamChat, type ChatMessage } from "../lib/stream";

export default function Page() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [waitingFirstToken, setWaitingFirstToken] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text || streaming) return;

    setError(null);
    setInput("");
    const history = messages.map((m) => ({ role: m.role, content: m.content }));
    setMessages((curr) => [
      ...curr,
      { role: "user", content: text },
      { role: "assistant", content: "" },
    ]);
    setStreaming(true);
    setWaitingFirstToken(true);

    try {
      for await (const delta of streamChat(text, history)) {
        setWaitingFirstToken(false);
        setMessages((curr) => {
          const updated = [...curr];
          const last = updated[updated.length - 1];
          updated[updated.length - 1] = { role: "assistant", content: last.content + delta };
          return updated;
        });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Stream failed");
      setMessages((curr) => curr.slice(0, -1));
    } finally {
      setStreaming(false);
      setWaitingFirstToken(false);
    }
  }

  return (
    <main className="mx-auto flex h-screen max-w-2xl flex-col p-4">
      <header className="mb-4 border-b border-zinc-200 pb-3">
        <h1 className="text-lg font-semibold">Streaming Privacy Stack</h1>
        <p className="text-xs text-zinc-500">
          PII redacted before reaching Claude, restored before reaching you.
        </p>
      </header>

      <div ref={scrollRef} className="flex-1 space-y-4 overflow-y-auto pr-1">
        {messages.length === 0 && (
          <p className="text-sm text-zinc-400">
            Try: &ldquo;Onboard John Smith, starts Monday at Westmead Hospital&rdquo;.
          </p>
        )}
        {messages.map((m, i) => {
          const isLast = i === messages.length - 1;
          const showThinking = waitingFirstToken && isLast && m.role === "assistant" && !m.content;
          return (
            <div key={i}>
              <div className="mb-1 text-xs font-medium uppercase tracking-wide text-zinc-500">
                {m.role}
              </div>
              <div className="whitespace-pre-wrap rounded-md bg-white p-3 text-sm shadow-sm ring-1 ring-zinc-200">
                {showThinking ? <span className="text-zinc-400">thinking…</span> : m.content}
              </div>
            </div>
          );
        })}
        {error && (
          <div className="rounded-md bg-red-50 p-3 text-sm text-red-700 ring-1 ring-red-200">
            {error}
          </div>
        )}
      </div>

      <form onSubmit={handleSubmit} className="mt-4 flex gap-2">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={streaming}
          placeholder="Type a message…"
          className="flex-1 rounded-md border border-zinc-300 bg-white px-3 py-2 text-sm focus:border-zinc-500 focus:outline-none disabled:bg-zinc-100"
        />
        <button
          type="submit"
          disabled={streaming || !input.trim()}
          className="rounded-md bg-zinc-900 px-4 py-2 text-sm font-medium text-white disabled:bg-zinc-300"
        >
          {streaming ? "Streaming…" : "Send"}
        </button>
      </form>
    </main>
  );
}
