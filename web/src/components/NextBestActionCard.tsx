// src/components/NextBestActionCard.tsx
import { useEffect, useState } from 'react';
import { Sparkles, ArrowRight, RefreshCw, AlertCircle } from 'lucide-react';
import { AGENT_API_URL, getErrorMessage } from '../lib/supabase';
import type { AgentLanguage, NextBestActionResult } from '../types';

interface Props {
  deviceId: string;
  accessToken: string | null;
  language: AgentLanguage;
  refreshTrigger: number;
  onExecuteAction: (ctaTarget: string) => void;
}

const PRIORITY_META: Record<'high' | 'medium' | 'low', { label: string; badge: string }> = {
  high: { label: 'High Priority', badge: 'badge-danger' },
  medium: { label: 'Medium Priority', badge: 'badge-warning' },
  low: { label: 'Low Priority', badge: 'badge-success' },
};

export function NextBestActionCard({
  deviceId,
  accessToken,
  language,
  refreshTrigger,
  onExecuteAction,
}: Props) {
  const [data, setData] = useState<NextBestActionResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadRecommendation = async () => {
    if (!accessToken || !deviceId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(
        `${AGENT_API_URL}/agents/next-best-action/${encodeURIComponent(deviceId)}?lang=${encodeURIComponent(language)}`,
        {
          headers: { Authorization: `Bearer ${accessToken}` },
          signal: AbortSignal.timeout(15000),
        }
      );
      const body = await res.json().catch(() => ({}));
      if (!res.ok || !body.ok) {
        throw new Error(body.error || 'Could not load Next Best Action.');
      }
      setData(body as NextBestActionResult);
    } catch (err: unknown) {
      setError(getErrorMessage(err, 'Next Best Action unavailable (local agent offline).'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadRecommendation();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deviceId, accessToken, language, refreshTrigger]);

  const prio = PRIORITY_META[data?.priority || 'low'];

  return (
    <div className="card card-full">
      <div className="card-hdr" style={{ justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <Sparkles size={15} style={{ color: 'var(--accent)' }} />
          <span>Next Best Action</span>
          {data && <span className={`badge ${prio.badge}`}>{prio.label}</span>}
        </div>
        <button
          type="button"
          className="btn-secondary"
          onClick={() => void loadRecommendation()}
          disabled={loading}
          style={{ padding: '4px 10px', fontSize: 11 }}
        >
          <RefreshCw size={12} className={loading ? 'spin' : ''} />
          <span>{loading ? 'Analyzing…' : 'Refresh'}</span>
        </button>
      </div>

      {error ? (
        <div className="text-muted-sm" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <AlertCircle size={14} />
          <span>{error}</span>
        </div>
      ) : loading && !data ? (
        <div className="text-muted-sm">Analyzing your device telemetry and history…</div>
      ) : data ? (
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
          <div style={{ flex: 1, minWidth: 240 }}>
            <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 4 }}>{data.recommended_action}</div>
            <p className="text-muted-sm" style={{ margin: 0 }}>{data.reason}</p>
          </div>
          {data.cta_target !== 'none' && (
            <button
              type="button"
              className="btn-primary-sm"
              onClick={() => onExecuteAction(data.cta_target)}
            >
              <span>{data.cta_label}</span>
              <ArrowRight size={13} />
            </button>
          )}
        </div>
      ) : (
        <div className="text-muted-sm">Sign in with local agent running to see your next recommended action.</div>
      )}
    </div>
  );
}
