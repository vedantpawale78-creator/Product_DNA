// src/components/ScansAndTamperPanel.tsx
import { useState } from 'react';
import {
  Activity,
  Zap,
  ShieldAlert,
  CheckCircle2,
  AlertTriangle,
  Cpu,
} from 'lucide-react';
import { AGENT_API_URL, canRunScan } from '../lib/supabase';
import type { Scan, TamperEvent, UserProfile } from '../types';

interface Props {
  scans: Scan[];
  tamperEvents: TamperEvent[];
  profile: UserProfile | null;
  accessToken: string | null;
  scanning: boolean;
  onTriggerScan: () => Promise<void>;
  onRefresh: () => Promise<void>;
}

export function ScansAndTamperPanel({
  scans,
  tamperEvents,
  profile,
  accessToken,
  scanning,
  onTriggerScan,
  onRefresh,
}: Props) {
  const [simulating, setSimulating] = useState(false);
  const [note, setNote] = useState('Enclosure opened (software test trigger)');
  const [msg, setMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  const allowActions = !profile || canRunScan(profile.role);

  const handleSimulateTamper = async () => {
    setSimulating(true);
    setMsg(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/tamper/simulate`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        },
        body: JSON.stringify({ event_type: 'enclosure_opened', note }),
        signal: AbortSignal.timeout(35000),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        throw new Error(data.error || 'Tamper simulation failed.');
      }
      const changed = data.changed_components?.length
        ? `Changed components: ${data.changed_components.join(', ')}`
        : 'No hardware changes vs baseline';
      setMsg({
        type: 'ok',
        text: `Tamper workflow finished (${data.tamper_event?.status || 'recorded'}). ${changed}. Verification status: ${data.verification_status}.`,
      });
      await onRefresh();
    } catch (err: unknown) {
      setMsg({
        type: 'err',
        text:
          err instanceof Error
            ? `${err.message} (Make sure python api_server.py is running on port 8787.)`
            : 'Tamper simulation failed.',
      });
    } finally {
      setSimulating(false);
    }
  };

  return (
    <div className="dash">
      {msg && (
        <div className={`alert-banner ${msg.type === 'ok' ? 'alert-ok' : 'alert-err'}`}>
          {msg.type === 'ok' ? <CheckCircle2 size={15} /> : <AlertTriangle size={15} />}
          <span>{msg.text}</span>
        </div>
      )}

      {/* Software Tamper Detection Panel */}
      <div className="card card-full">
        <div className="section-header">
          <span className="section-icon"><ShieldAlert size={16} /></span>
          <span>Software Tamper Detection & Sensor Readiness</span>
          <div className="section-header-action">
            <span className="badge badge-info">Physical Sensor Slot: Ready (Software Mode)</span>
          </div>
        </div>

        <p className="text-muted-sm" style={{ marginBottom: 14 }}>
          Simulating a tamper event records the timestamped event, executes a fresh hardware scan, compares every
          component against the OEM baseline, saves changed components, and updates the device verification status.
        </p>

        <div className="tamper-controls">
          <input
            type="text"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Simulation note..."
            className="tamper-input"
          />
          <button
            type="button"
            className="btn-danger"
            onClick={handleSimulateTamper}
            disabled={simulating || !allowActions}
          >
            <ShieldAlert size={14} />
            <span>{simulating ? 'Running Tamper Workflow…' : 'Simulate Tamper Event'}</span>
          </button>
        </div>

        <div style={{ marginTop: 18 }}>
          <div className="sub-section-label">Tamper Events Log ({tamperEvents.length})</div>
          {tamperEvents.length === 0 ? (
            <div className="all-clean-box small">
              <CheckCircle2 size={16} style={{ color: 'var(--success)' }} />
              <span>No tamper events recorded.</span>
            </div>
          ) : (
            <div className="timeline-list">
              {tamperEvents.map((t) => {
                const changed = t.metadata?.changed_components || [];
                return (
                  <div key={t.id} className="timeline-item">
                    <div className="timeline-top">
                      <strong>{t.event_type.replace(/_/g, ' ')}</strong>
                      <span
                        className={`badge ${
                          t.status === 'verified_no_change'
                            ? 'badge-success'
                            : t.status === 'verified_change'
                              ? 'badge-danger'
                              : 'badge-warning'
                        }`}
                      >
                        {t.status.replace(/_/g, ' ')}
                      </span>
                    </div>
                    <div className="timeline-meta">
                      <span>Source: {t.source}</span>
                      <span>· {new Date(t.detected_at).toLocaleString()}</span>
                    </div>
                    {t.metadata?.note && <p className="timeline-desc">{t.metadata.note}</p>}
                    {changed.length > 0 && (
                      <div style={{ marginTop: 6, display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                        {changed.map((c) => (
                          <span key={c} className="badge badge-danger">{c}</span>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Diagnostic Scan Log */}
      <div className="card card-full">
        <div className="section-header">
          <span className="section-icon"><Activity size={16} /></span>
          <span>Diagnostic Scan History ({scans.length})</span>
          <div className="section-header-action">
            <button
              type="button"
              className="btn-secondary"
              onClick={onTriggerScan}
              disabled={scanning || !allowActions}
            >
              <Zap size={13} className={scanning ? 'spin' : ''} />
              <span>{scanning ? 'Scanning…' : 'Run Scan Now'}</span>
            </button>
          </div>
        </div>

        {scans.length === 0 ? (
          <div className="placeholder-center">No scans recorded yet.</div>
        ) : (
          <div className="scans-list">
            {scans.map((s, idx) => {
              const critFlags = s.flags?.filter((f) => f.severity === 'critical') || [];
              const clean = (s.flags?.length || 0) === 0;
              const scanDate = new Date(s.created_at);

              return (
                <div key={s.id} className={`scan-entry ${clean ? '' : 'scan-entry-flagged'}`}>
                  <div className="scan-entry-left">
                    <div className={`scan-icon-wrap ${clean ? 'ok' : critFlags.length > 0 ? 'crit' : 'warn'}`}>
                      {clean ? <CheckCircle2 size={16} /> : <AlertTriangle size={16} />}
                    </div>
                    <div>
                      <div className="scan-title">
                        <span>Scan #{scans.length - idx}</span>
                        {idx === 0 && <span className="badge badge-info">Latest</span>}
                        {s.scan_type && <span className="badge badge-muted">{s.scan_type.replace(/_/g, ' ')}</span>}
                        {clean ? (
                          <span className="badge badge-success">Matched Baseline</span>
                        ) : (
                          <span className="badge badge-warning">{s.flags.length} Flag(s)</span>
                        )}
                      </div>
                      <div className="scan-time">{scanDate.toLocaleString()}</div>
                    </div>
                  </div>

                  <div className="scan-entry-right">
                    <div className="scan-meta-item">
                      <span className="label"><Cpu size={11} /> CPU</span>
                      <span className="val">{s.snapshot?.cpu?.model || '—'}</span>
                    </div>
                    <div className="scan-meta-item">
                      <span className="label">RAM</span>
                      <span className="val">{s.snapshot?.ram?.[0]?.summary?.installed_gb ?? s.snapshot?.ram?.[0]?.summary?.total_gb ?? '—'} GB</span>
                    </div>
                    <div className="scan-meta-item">
                      <span className="label">Battery</span>
                      <span className="val">
                        {s.snapshot?.battery?.available === false
                          ? 'N/A'
                          : s.snapshot?.battery?.health_pct != null
                            ? `${s.snapshot.battery.health_pct}% health`
                            : '—'}
                      </span>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
