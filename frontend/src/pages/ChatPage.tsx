import { useEffect, useRef, useState, type FormEvent } from 'react';
import { api } from '../api/client';
import { PageHeader } from '../components/PageHeader';

const SECRET_KEY = 'garmin-stats-chat-secret';

type ChatTurn = {
  role: 'user' | 'assistant';
  content: string;
};

function readStoredSecret(): string {
  try {
    return localStorage.getItem(SECRET_KEY) ?? '';
  } catch {
    return '';
  }
}

function storeSecret(value: string) {
  try {
    localStorage.setItem(SECRET_KEY, value);
  } catch {
    /* private mode */
  }
}

export function ChatPage() {
  const [secret, setSecret] = useState(readStoredSecret);
  const [secretDraft, setSecretDraft] = useState('');
  const [draft, setDraft] = useState('');
  const [messages, setMessages] = useState<ChatTurn[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const list = listRef.current;
    if (!list) return;
    list.scrollTop = list.scrollHeight;
    list.lastElementChild?.scrollIntoView({ block: 'nearest' });
  }, [messages, loading]);

  function saveSecret(event: FormEvent) {
    event.preventDefault();
    const next = secretDraft.trim();
    if (!next) return;
    storeSecret(next);
    setSecret(next);
    setSecretDraft('');
    setError(null);
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || loading || !secret) return;
    const nextMessages: ChatTurn[] = [...messages, { role: 'user', content: text }];
    setMessages(nextMessages);
    setDraft('');
    setLoading(true);
    setError(null);
    try {
      const result = await api.chat(nextMessages, secret);
      setMessages([...nextMessages, { role: 'assistant', content: result.reply }]);
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Chat failed';
      setError(message);
      if (message.toLowerCase().includes('not accepted') || message.toLowerCase().includes('not found')) {
        try {
          localStorage.removeItem(SECRET_KEY);
        } catch {
          /* private mode */
        }
        setSecret('');
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="page page-chat">
      <PageHeader title="Chat" subtitle="Ask about your training. Answers use your Garmin data." />

      {!secret ? (
        <form className="section-card chat-secret-card" onSubmit={saveSecret}>
          <h2 className="section-title">Chat secret</h2>
          <p className="chat-secret-copy">Enter the chat secret once. It stays in this browser.</p>
          {error ? <div className="error">{error}</div> : null}
          <input
            className="chat-input"
            type="password"
            autoComplete="off"
            value={secretDraft}
            onChange={(event) => setSecretDraft(event.target.value)}
            placeholder="Chat secret"
            aria-label="Chat secret"
          />
          <button className="btn-primary" type="submit" disabled={!secretDraft.trim()}>
            Save
          </button>
        </form>
      ) : (
        <section className="section-card chat-card">
          <div className="chat-list" ref={listRef}>
            {messages.length === 0 && !loading ? (
              <div className="empty">Ask about recent sessions, totals, or a specific activity.</div>
            ) : null}
            {messages.map((message, index) => (
              <div key={`${message.role}-${index}`} className={`chat-bubble chat-bubble--${message.role}`}>
                {message.content}
              </div>
            ))}
            {loading ? <div className="loading">Thinking…</div> : null}
          </div>
          {error ? <div className="error">{error}</div> : null}
          <form className="chat-composer" onSubmit={send}>
            <textarea
              className="chat-input chat-textarea"
              rows={2}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="Ask about your training"
              aria-label="Chat message"
              disabled={loading}
            />
            <button className="btn-primary" type="submit" disabled={loading || !draft.trim()}>
              Send
            </button>
          </form>
        </section>
      )}
    </main>
  );
}
