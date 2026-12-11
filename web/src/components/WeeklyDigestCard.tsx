// src/components/WeeklyDigestCard.tsx
import { useEffect, useState } from 'react';
import { Bell, Check, RefreshCw, Settings, AlertCircle } from 'lucide-react';
import { AGENT_API_URL, getErrorMessage } from '../lib/supabase';
import type { AgentLanguage, WeeklyDigestRecord } from '../types';

interface Props {
  deviceId: string;
  accessToken: string | null;
  language: AgentLanguage;
  onOpenSettings?: () => void;
  compact?: boolean;
}

export function WeeklyDigestCard({
  deviceId,
  accessToken,
  language,
  onOpenSettings,
  compact = false,
}: Props) {
  const [digests, setDigests] = useState<WeeklyDigestRecord[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [checking, setChecking] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadDigests = async () => {
    if (!accessToken) return;
    setLoading(true);
    setError(null);
    try {
      const qs = deviceId ? `?device_id=${encodeURIComponent(deviceId)}` : '';
      const res = await fetch(`${AGENT_API_URL}/agents/digest${qs}`, {
        headers: { Authorization: `Bearer ${accessToken}` },
        signal: AbortSignal.timeout(12000),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok || !body.ok) {
        throw new Error(body.error || 'Could not load weekly digests.');
      }
      setDigests((body.digests || []) as WeeklyDigestRecord[]);
      setUnreadCount(Number(body.unread_count || 0));
    } catch (err: unknown) {
      setError(getErrorMessage(err, 'Weekly digest service unavailable.'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadDigests();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deviceId, accessToken, language]);

  const handleCheckNow = async () => {
    if (!accessToken || !deviceId) return;
    setChecking(true);
    setMsg(null);
    setError(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/agents/digest/run`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${accessToken}`,
        },
        body: JSON.stringify({ device_id: deviceId, lang: language }),
        signal: AbortSignal.timeout(20000),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok || !body.ok) {
        throw new Error(body.error || 'Weekly digest check failed.');
      }
      if (body.skipped) {
        setMsg(
          body.reason === 'no_meaningful_changes'
            ? 'No new meaningful changes since your last update — no unnecessary alert sent.'
            : body.reason === 'weekly_digest_disabled'
              ? 'Weekly digest is disabled in your Account preferences.'
              : 'This week’s update has already been delivered.'
        );
      } else {
        setMsg('New weekly digest generated.');
      }
      await loadDigests();
    } catch (err: unknown) {
      setError(getErrorMessage(err, 'Could not run digest check.'));
    } finally {
      setChecking(false);
    }
  };

  const handleMarkRead = async (id: string) => {
    if (!accessToken) return;
    try {
      await fetch(`${AGENT_API_URL}/agents/digest/${encodeURIComponent(id)}/read`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${accessToken}` },
      });
      await loadDigests();
    } catch {
      // Ignore transient UI error
    }
  };

  const visibleDigests = compact ? digests.slice(0, 1) : digests;

  return (
    <div className="card card-full">
      <div className="card-hdr" style={{ justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <Bell size={15} style={{ color: 'var(--accent)' }} />
          <span>Weekly Digest & Notifications</span>
          {unreadCount > 0 && <span className="badge badge-info">{unreadCount} Unread</span>}
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => void handleCheckNow()}
            disabled={checking || !deviceId}
            style={{ padding: '4px 10px', fontSize: 11 }}
          >
            <RefreshCw size={12} className={checking ? 'spin' : ''} />
            <span>{checking ? 'Checking…' : 'Check Weekly Update'}</span>
          </button>
          {onOpenSettings && (
            <button
              type="button"
              className="btn-secondary"
              onClick={onOpenSettings}
              style={{ padding: '4px 10px', fontSize: 11 }}
            >
              <Settings size={12} />
              <span>Language & Preferences</span>
            </button>
          )}
        </div>
      </div>

      {msg && (
        <div className="alert-banner alert-ok" style={{ marginBottom: 10 }}>
          <span>{msg}</span>
        </div>
      )}
      {error && (
        <div className="text-muted-sm" style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
          <AlertCircle size={13} />
          <span>{error}</span>
        </div>
      )}

      {loading && digests.length === 0 ? (
        <div className="text-muted-sm">Loading weekly updates…</div>
      ) : visibleDigests.length === 0 ? (
        <div className="text-muted-sm">
          No weekly updates yet. Digests are generated automatically once a week only when meaningful device changes occur.
        </div>
      ) : (
        <div className="timeline-list">
          {visibleDigests.map((d) => (
            <div key={d.id} className="timeline-item">
              <div className="timeline-top">
                <strong>{d.title}</strong>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <span className="badge badge-muted">{d.period_key}</span>
                  {d.in_app_status === 'unread' ? (
                    <button
                      type="button"
                      className="btn-secondary"
                      onClick={() => void handleMarkRead(d.id)}
                      style={{ padding: '2px 8px', fontSize: 11 }}
                    >
                      <Check size={11} /> Mark Read
                    </button>
                  ) : (
                    <span className="badge badge-success">Read</span>
                  )}
                </div>
              </div>
              <ul className="recs-list" style={{ marginTop: 6, marginBottom: 6 }}>
                {(d.bullets || []).map((b, i) => (
                  <li key={i} className="text-muted-sm">• {b}</li>
                ))}
              </ul>
              <div className="text-muted-sm">
                <strong>Recommended Action:</strong> {d.recommended_action}
              </div>
              <div className="timeline-meta" style={{ marginTop: 4 }}>
                <span>{new Date(d.created_at).toLocaleString()}</span>
                <span>· Language: {d.language.toUpperCase()}</span>
                {d.email_status === 'sent' && <span>· Email sent</span>}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
