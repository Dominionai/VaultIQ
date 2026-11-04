"use client";

import { Fragment, useEffect, useRef, useState, type FormEvent } from "react";

import AppShell from "@/components/AppShell";
import { api, ApiError, type ChatSource, type ChatTurn } from "@/lib/api";

interface Message {
  role: "user" | "assistant";
  content: string;
  sources?: ChatSource[];
  cached?: boolean;
  error?: boolean;
}

/** Turns "[1]" markers in an answer into buttons that highlight the matching source. */
function AnswerText({
  text,
  sourceCount,
  onCite,
}: {
  text: string;
  sourceCount: number;
  onCite: (number: number) => void;
}) {
  const parts = text.split(/(\[\d+\])/g);

  return (
    <>
      {parts.map((part, index) => {
        const match = /^\[(\d+)\]$/.exec(part);
        const number = match ? Number(match[1]) : 0;

        if (match && number >= 1 && number <= sourceCount) {
          return (
            <button
              key={index}
              type="button"
              className="cite"
              aria-label={`Show source ${number}`}
              onClick={() => onCite(number)}
            >
              [{number}]
            </button>
          );
        }

        return <Fragment key={index}>{part}</Fragment>;
      })}
    </>
  );
}

function Sources({
  sources,
  active,
  onOpen,
}: {
  sources: ChatSource[];
  active: number | null;
  onOpen: (documentId: number) => void;
}) {
  // Only show excerpts the answer actually used. The number stays the one the
  // model wrote, so [2] still means the second excerpt even if [1] is hidden.
  const used = sources
    .map((source, index) => ({ source, number: index + 1 }))
    .filter((entry) => entry.source.cited);

  if (used.length === 0) return null;

  return (
    <div className="sources">
      <strong>Sources</strong>
      {used.map(({ source, number }) => (
        <div
          key={`${source.document_id}-${number}`}
          id={`source-${number}`}
          className={`source${active === number ? " active" : ""}`}
        >
          <div>
            [{number}]{" "}
            <button
              type="button"
              className="link"
              title="Open the original file"
              onClick={() => onOpen(source.document_id)}
            >
              {source.title}
            </button>{" "}
            <span className="badge">{source.category}</span>
            {source.page !== null && <span className="muted"> · page {source.page}</span>}
          </div>
          <div className="muted">{source.snippet}</div>
        </div>
      ))}
    </div>
  );
}

function Conversation() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [active, setActive] = useState<{ message: number; source: number } | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  async function ask(event: FormEvent) {
    event.preventDefault();

    const text = question.trim();
    if (!text || busy) return;

    // Only real answers count as history; error messages are not part of the conversation.
    const history: ChatTurn[] = messages
      .filter((message) => !message.error)
      .map((message) => ({ role: message.role, content: message.content }));

    setMessages((current) => [...current, { role: "user", content: text }]);
    setQuestion("");
    setBusy(true);

    try {
      const result = await api.chat(text, history);

      setMessages((current) => [
        ...current,
        {
          role: "assistant",
          content: result.answer,
          sources: result.sources,
          cached: result.cached,
        },
      ]);
    } catch (caught) {
      const message = caught instanceof ApiError ? caught.message : "Something went wrong.";
      setMessages((current) => [...current, { role: "assistant", content: message, error: true }]);
    } finally {
      setBusy(false);
    }
  }

  async function openFile(documentId: number) {
    setFileError(null);

    try {
      await api.openDocument(documentId);
    } catch (caught) {
      setFileError(caught instanceof ApiError ? caught.message : "Could not open the file.");
    }
  }

  function showSource(messageIndex: number, number: number) {
    setActive({ message: messageIndex, source: number });
    document
      .getElementById(`source-${number}`)
      ?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  return (
    <>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div>
          <h1>Ask VaultIQ</h1>
          <p className="muted">Answers come only from documents your role is allowed to read.</p>
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            className="secondary"
            onClick={() => {
              setMessages([]);
              setActive(null);
            }}
          >
            New chat
          </button>
        )}
      </div>

      <div className="chat" aria-live="polite">
        {messages.length === 0 && (
          <div className="card muted">
            Try: &ldquo;How many days of annual leave do employees get?&rdquo;
          </div>
        )}

        {messages.map((message, index) => (
          <div key={index} className={`message ${message.role}`}>
            {message.error ? (
              <span className="alert error">{message.content}</span>
            ) : message.role === "assistant" ? (
              <AnswerText
                text={message.content}
                sourceCount={message.sources?.length ?? 0}
                onCite={(number) => showSource(index, number)}
              />
            ) : (
              message.content
            )}

            {message.sources && message.sources.length > 0 && (
              <Sources
                sources={message.sources}
                active={active?.message === index ? active.source : null}
                onOpen={openFile}
              />
            )}

            {message.cached && <div className="muted">Answered from cache</div>}
          </div>
        ))}

        {fileError && <div className="alert error">{fileError}</div>}

        {busy && <div className="message assistant muted">Thinking...</div>}
        <div ref={endRef} />
      </div>

      <form className="composer" onSubmit={ask}>
        <input
          aria-label="Your question"
          placeholder="Ask a question..."
          maxLength={1000}
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
        />
        <button type="submit" disabled={busy || !question.trim()}>
          Send
        </button>
      </form>
    </>
  );
}

export default function ChatPage() {
  return <AppShell>{() => <Conversation />}</AppShell>;
}
