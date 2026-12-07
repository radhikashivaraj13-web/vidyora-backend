import { useEffect, useRef, useState } from "react";
import { askQuestion, getConversation, listConversations } from "../api.js";

const LEGACY_SOURCE_PREFACE = /^(?:based on (?:the )?uploaded notes(?:, with an additional mathematical explanation)?|additional mathematical explanation beyond the uploaded notes)\s*:\s*/i;

function cleanLegacyAnswer(answer) {
  return answer.replace(LEGACY_SOURCE_PREFACE, "").trimStart();
}

function MessageBubble({ message }) {
  if (message.role === "user") {
    return (
      <div className="message-row user-row">
        <div className="user-message">{message.content}</div>
        <span className="avatar student-avatar" aria-label="You">Y</span>
      </div>
    );
  }

  return (
    <div className="message-row assistant-row">
      <span className="avatar mentor-avatar" aria-hidden="true">m</span>
      <div className="assistant-message">
        <p className="answer-text">{cleanLegacyAnswer(message.content)}</p>
        {message.sources?.length > 0 && (
          <div className="source-citations" aria-label="Citations">
            {message.sources.map((source) => (
              <span
                className="source-citation"
                key={`${source.document_name}-${source.page_number}`}
              >
                {source.document_name} · p. {source.page_number}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

export default function ChatWorkspace({ user }) {
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState([]);
  const [conversationId, setConversationId] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const messagesEndRef = useRef(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, loading]);

  useEffect(() => {
    let active = true;
    async function restoreConversation() {
      try {
        const conversations = await listConversations();
        if (!active || conversations.length === 0) return;
        const latest = conversations[0];
        const conversation = await getConversation(latest.conversation_id);
        if (!active) return;
        setConversationId(conversation.conversation_id);
        setMessages(
          conversation.turns.flatMap((turn) => {
            const assistant = turn.response
              ? {
                  role: "assistant",
                  content: cleanLegacyAnswer(turn.response.answer),
                  sources: turn.response.sources,
                }
              : { role: "assistant", content: cleanLegacyAnswer(turn.answer) };
            return [
              { role: "user", content: turn.question },
              assistant,
            ];
          }),
        );
      } catch (requestError) {
        if (active) setError(requestError.message);
      }
    }
    restoreConversation();
    return () => {
      active = false;
    };
  }, [user.user_id]);

  function startNewConversation() {
    setMessages([]);
    setConversationId(null);
    setQuestion("");
    setError("");
  }

  async function handleSubmit(event) {
    event.preventDefault();
    const trimmedQuestion = question.trim();
    if (trimmedQuestion.length < 2 || loading) return;

    setError("");
    setQuestion("");
    setMessages((current) => [...current, { role: "user", content: trimmedQuestion }]);
    setLoading(true);

    const payload = {
      question: trimmedQuestion,
    };
    if (conversationId) payload.conversation_id = conversationId;

    try {
      const response = await askQuestion(payload);
      setConversationId(response.conversation_id);
      setMessages((current) => [
        ...current,
        {
          role: "assistant",
          content: response.answer,
          sources: response.sources,
        },
      ]);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="panel chat-panel">
      <div className="chat-topbar">
        <div className="chat-title">
          <span className="chat-title-icon" aria-hidden="true">✳</span>
          <div>
            <span className="eyebrow">CHAT</span>
            <h2>VIDYORA</h2>
          </div>
        </div>
        <button className="button button-secondary new-chat-button" type="button" onClick={startNewConversation}>
          <span aria-hidden="true">＋</span> New chat
        </button>
      </div>

      <div className="conversation" aria-live="polite">
        {messages.length === 0 ? (
          <div className="welcome-state">
            <span className="welcome-orbit" aria-hidden="true">
              <span>∑</span>
              <i>＋</i>
              <b>÷</b>
            </span>
            <h3>Ask a question</h3>
            <p>
              Ask a question, explore an idea, or work through a problem.
            </p>
            <div className="prompt-suggestions">
              {[
                "Can you explain square numbers?",
                "Show me a step-by-step example.",
                "How do I find the area of a triangle?",
              ].map((suggestion) => (
                <button key={suggestion} type="button" onClick={() => setQuestion(suggestion)}>
                  {suggestion}<span aria-hidden="true">↗</span>
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="message-list">
            {messages.map((message, index) => <MessageBubble key={`${message.role}-${index}`} message={message} />)}
            {loading && (
              <div className="message-row assistant-row">
                <span className="avatar mentor-avatar" aria-hidden="true">m</span>
                <div className="typing-indicator" role="status"><i /><i /><i /><span>Thinking through it…</span></div>
              </div>
            )}
            {error && <div className="chat-error" role="alert"><span>!</span>{error}</div>}
            <div ref={messagesEndRef} />
          </div>
        )}
      </div>

      {error && messages.length === 0 && (
        <div className="chat-error chat-empty-error" role="alert">
          <span>!</span>{error}
        </div>
      )}
      <form className="chat-composer" onSubmit={handleSubmit}>
        <div className="composer-box">
          <textarea
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                event.currentTarget.form.requestSubmit();
              }
            }}
            placeholder="Say hello or ask a maths question…"
            rows={1}
            maxLength={4000}
            disabled={loading}
            aria-label="Your mathematics question"
          />
          <button
            className="send-button"
            type="submit"
            aria-label="Send question"
            disabled={question.trim().length < 2 || loading}
          >
            {loading ? <span className="spinner light" /> : <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 14-7-4.5 14-2.4-5.1L5 12Z" /><path d="m12.1 13.9 6.9-8.9" /></svg>}
          </button>
        </div>
        <div className="composer-footnote">
          <span>AI can make mistakes. Check important work against your class notes.</span>
          <span>{question.length}/4000</span>
        </div>
      </form>
    </section>
  );
}
