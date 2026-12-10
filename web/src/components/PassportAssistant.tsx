// src/components/PassportAssistant.tsx
import { useEffect, useState } from 'react';
import { MessageSquare, Send, Sparkles } from 'lucide-react';

interface Props {
  deviceId: string;
}

interface ChatMessage {
  role: 'user' | 'assistant';
  text: string;
}

const SUGGESTED_QUESTIONS = [
  'Has any hardware component been replaced or upgraded?',
  'What is the battery health and remaining useful life?',
  'Is this device verified and is the warranty active?',
];

export function PassportAssistant({ deviceId }: Props) {
  const supabaseUrl = ((import.meta.env.VITE_SUPABASE_URL as string | undefined) || '').replace(/\/$/, '');
  const supabaseAnonKey = (import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined) || '';
  const endpoint = supabaseUrl ? `${supabaseUrl}/functions/v1/passport-assistant` : '';

  const [enabled, setEnabled] = useState(false);
  const [checked, setChecked] = useState(!endpoint || !supabaseAnonKey);
  const [language, setLanguage] = useState<'English' | 'Hindi' | 'Marathi'>('English');
  const [question, setQuestion] = useState('');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!endpoint || !supabaseAnonKey) {
      return;
    }
    let active = true;
    fetch(endpoint, {
      method: 'GET',
      headers: {
        apikey: supabaseAnonKey,
        Authorization: `Bearer ${supabaseAnonKey}`,
      },
      signal: AbortSignal.timeout(5000),
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!active) return;
        setEnabled(Boolean(data?.enabled));
        setChecked(true);
      })
      .catch(() => {
        if (!active) return;
        setEnabled(false);
        setChecked(true);
      });
    return () => {
      active = false;
    };
  }, [endpoint, supabaseAnonKey]);

  if (!checked || !enabled) {
    return null;
  }

  const submitQuestion = async (rawQuestion: string) => {
    const trimmed = rawQuestion.trim();
    if (!trimmed || trimmed.length > 300 || asking) return;
    setAsking(true);
    setError(null);
    setMessages((prev) => [...prev, { role: 'user', text: trimmed }]);
    setQuestion('');

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          apikey: supabaseAnonKey,
          Authorization: `Bearer ${supabaseAnonKey}`,
        },
        body: JSON.stringify({
          passport_id: deviceId,
          question: trimmed,
          language,
        }),
        signal: AbortSignal.timeout(20000),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok || typeof data.answer !== 'string') {
        setError(data.error || 'Assistant is currently unavailable. Please try again.');
        return;
      }
      setMessages((prev) => [...prev, { role: 'assistant', text: data.answer }]);
    } catch {
      setError('Unable to reach the passport assistant right now.');
    } finally {
      setAsking(false);
    }
  };

  return (
    <div className="card card-full no-print">
      <div className="section-header" style={{ justifyContent: 'space-between' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span className="section-icon">
            <MessageSquare size={16} />
          </span>
          <span>Ask This Device</span>
          <span className="badge badge-info">
            <Sparkles size={10} style={{ marginRight: 4 }} />
            Passport Q&amp;A
          </span>
        </div>

        <select
          className="device-select"
          value={language}
          onChange={(e) => setLanguage(e.target.value as 'English' | 'Hindi' | 'Marathi')}
          aria-label="Assistant language"
        >
          <option value="English">English</option>
          <option value="Hindi">Hindi</option>
          <option value="Marathi">Marathi</option>
        </select>
      </div>

      <p className="text-muted-sm" style={{ marginBottom: 10 }}>
        Answers come from this public passport record only. No legal, safety, or price guarantees are provided.
      </p>

      <div className="suggested-chips">
        {SUGGESTED_QUESTIONS.map((q) => (
          <button
            key={q}
            type="button"
            className="btn-secondary"
            disabled={asking}
            onClick={() => void submitQuestion(q)}
          >
            {q}
          </button>
        ))}
      </div>

      {messages.length > 0 && (
        <div className="assistant-chat-log">
          {messages.map((m, idx) => (
            <div
              key={idx}
              className={`assistant-msg ${m.role === 'user' ? 'assistant-msg-user' : 'assistant-msg-bot'}`}
            >
              {m.text}
            </div>
          ))}
        </div>
      )}

      {error && (
        <div className="alert-banner alert-err" style={{ marginBottom: 10 }}>
          <span>{error}</span>
        </div>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submitQuestion(question);
        }}
        className="welcome-search-row"
      >
        <input
          type="text"
          maxLength={300}
          className="welcome-input"
          placeholder="Ask a question about this device passport (max 300 chars)..."
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          disabled={asking}
        />
        <button type="submit" className="btn-primary" disabled={asking || !question.trim()}>
          <Send size={14} />
          <span>{asking ? 'Asking…' : 'Ask'}</span>
        </button>
      </form>
    </div>
  );
}
