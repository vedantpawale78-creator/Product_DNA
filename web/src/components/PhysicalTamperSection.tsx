// src/components/PhysicalTamperSection.tsx
import { useEffect, useRef, useState } from 'react';
import {
  Cpu,
  ShieldAlert,
  RefreshCw,
  Plug,
  Unplug,
  AlertTriangle,
  CheckCircle2,
  Eye,
  X,
} from 'lucide-react';
import { AGENT_API_URL, getErrorMessage } from '../lib/supabase';
import type { SerialPortInfo, TamperEvent, TamperSensorStatus } from '../types';

interface Props {
  deviceId: string;
  accessToken: string | null;
  tamperEvents: TamperEvent[];
  allowConfigure: boolean;
  onRefresh: () => Promise<void>;
  onViewVerificationReport?: () => void;
}

const CONNECTION_META: Record<string, { label: string; badge: string }> = {
  connected: { label: 'Connected', badge: 'badge-success' },
  disconnected: { label: 'Disconnected', badge: 'badge-muted' },
  reconnecting: { label: 'Reconnecting', badge: 'badge-warning' },
  error: { label: 'Error', badge: 'badge-danger' },
  not_configured: { label: 'Not Configured', badge: 'badge-muted' },
};

const ENCLOSURE_META: Record<string, { label: string; badge: string }> = {
  closed: { label: 'Device Closed (Magnet Connected)', badge: 'badge-success' },
  tampered: { label: 'Tampering Detected (Magnet Connection Lost)', badge: 'badge-danger' },
  unknown: { label: 'Unknown', badge: 'badge-muted' },
};

function formatTamperVerificationOutcome(ev: {
  verification_outcome?: string | null;
  status?: string;
  metadata?: { verification_outcome?: string };
}): { label: string; badge: string } {
  const outcome = ev.verification_outcome || ev.metadata?.verification_outcome;
  if (outcome === 'tampering_detected_changes_found' || ev.status === 'verified_change') {
    return { label: 'Tampering Detected – Hardware Changes Found', badge: 'badge-danger' };
  }
  if (outcome === 'tampering_detected_no_changes' || ev.status === 'verified_no_change') {
    return { label: 'Tampering Detected – No Hardware Changes Found', badge: 'badge-warning' };
  }
  if (outcome === 'hardware_verification_failed') {
    return { label: 'Hardware Verification Failed', badge: 'badge-danger' };
  }
  if (outcome === 'enclosure_opened_waiting_close') {
    return { label: 'Enclosure Open (Awaiting Magnet Reconnect)', badge: 'badge-danger' };
  }
  return { label: 'Verification Pending', badge: 'badge-warning' };
}

export function PhysicalTamperSection({
  deviceId,
  accessToken,
  tamperEvents,
  allowConfigure,
  onRefresh,
  onViewVerificationReport,
}: Props) {
  const [status, setStatus] = useState<TamperSensorStatus | null>(null);
  const [ports, setPorts] = useState<SerialPortInfo[]>([]);
  const [selectedPort, setSelectedPort] = useState<string>('auto');
  const [polarityVerified, setPolarityVerified] = useState<boolean>(true);
  const [invertedPolarity, setInvertedPolarity] = useState<boolean>(false);
  const [portChoiceInitialized, setPortChoiceInitialized] = useState(false);

  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);
  const wasVerifyingRef = useRef(false);

  const fetchSensorData = async () => {
    if (!accessToken) return;
    try {
      const [stRes, ptRes] = await Promise.all([
        fetch(`${AGENT_API_URL}/tamper/sensor/status`, {
          headers: { Authorization: `Bearer ${accessToken}` },
          signal: AbortSignal.timeout(8000),
        }),
        fetch(`${AGENT_API_URL}/tamper/sensor/ports`, {
          headers: { Authorization: `Bearer ${accessToken}` },
          signal: AbortSignal.timeout(8000),
        }),
      ]);
      const stJson = (await stRes.json().catch(() => null)) as TamperSensorStatus | null;
      const ptJson = (await ptRes.json().catch(() => null)) as { ok?: boolean; ports?: SerialPortInfo[] } | null;

      if (stRes.ok && stJson?.ok) {
        setStatus(stJson);
        if (!portChoiceInitialized && stJson.configured) {
          setSelectedPort(stJson.port_name || 'auto');
          setPolarityVerified(stJson.polarity_verified ?? true);
          setInvertedPolarity(Boolean(stJson.inverted_polarity));
          setPortChoiceInitialized(true);
        }
        const nowVerifying = Boolean(stJson.verification_in_progress);
        if (wasVerifyingRef.current && !nowVerifying) {
          void onRefresh();
        }
        wasVerifyingRef.current = nowVerifying;
      }
      if (ptRes.ok && ptJson?.ok && Array.isArray(ptJson.ports)) {
        setPorts(ptJson.ports);
      }
    } catch {
      // Local agent offline; keep existing UI operational
    }
  };

  useEffect(() => {
    if (!accessToken) return;
    let active = true;
    const run = async () => {
      if (active) await fetchSensorData();
    };
    const initTimer = window.setTimeout(() => {
      void run();
    }, 0);
    const interval = window.setInterval(() => {
      void run();
    }, 1500);
    return () => {
      active = false;
      window.clearTimeout(initTimer);
      window.clearInterval(interval);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accessToken, deviceId]);

  const handleConfigure = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!accessToken || !deviceId) return;
    setBusy(true);
    setFeedback(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/tamper/sensor/configure`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${accessToken}`,
        },
        body: JSON.stringify({
          device_id: deviceId,
          port_name: selectedPort,
          baud_rate: 115200,
          polarity_verified: polarityVerified,
          inverted_polarity: invertedPolarity,
          auto_connect: true,
        }),
        signal: AbortSignal.timeout(12000),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok || !body.ok) {
        throw new Error(body.error || 'Failed to configure ESP-12E sensor.');
      }
      setStatus(body as TamperSensorStatus);
      setFeedback({
        type: 'ok',
        text: `ESP-12E sensor bound to ${deviceId} (port: ${selectedPort}, 115200 baud) — continuously monitoring.`,
      });
    } catch (err: unknown) {
      setFeedback({ type: 'err', text: getErrorMessage(err, 'Could not configure sensor.') });
    } finally {
      setBusy(false);
    }
  };

  const handleToggleConnection = async (connect: boolean) => {
    if (!accessToken) return;
    setBusy(true);
    setFeedback(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/tamper/sensor/${connect ? 'connect' : 'disconnect'}`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${accessToken}` },
        signal: AbortSignal.timeout(10000),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok || !body.ok) {
        throw new Error(body.error || 'Sensor connection command failed.');
      }
      setStatus(body as TamperSensorStatus);
    } catch (err: unknown) {
      setFeedback({ type: 'err', text: getErrorMessage(err, 'Sensor connection error.') });
    } finally {
      setBusy(false);
    }
  };

  const handleDismissAlert = async () => {
    if (!accessToken) return;
    await fetch(`${AGENT_API_URL}/tamper/sensor/dismiss-alert`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${accessToken}` },
    }).catch(() => null);
    await fetchSensorData();
  };

  const connMeta = CONNECTION_META[status?.connection_status || 'not_configured'] || CONNECTION_META.not_configured;
  const encMeta = ENCLOSURE_META[status?.enclosure_state || 'unknown'] || ENCLOSURE_META.unknown;
  const alert = status?.latest_alert;
  const isMagnetLost = status?.enclosure_state === 'tampered';
  const showAlert = isMagnetLost || Boolean(alert && (status?.verification_in_progress || alert.device_id === deviceId));

  return (
    <div className="card card-full">
      <div className="section-header">
        <span className="section-icon"><Cpu size={16} /></span>
        <span>Physical Tamper Detection (ESP-12E Reed Sensor)</span>
        <div className="section-header-action" style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <span className={`badge ${connMeta.badge}`}>Sensor: {connMeta.label}</span>
          <span className={`badge ${encMeta.badge}`}>Enclosure: {encMeta.label}</span>
        </div>
      </div>

      {feedback && (
        <div className={`alert-banner ${feedback.type === 'ok' ? 'alert-ok' : 'alert-err'}`} style={{ marginBottom: 12 }}>
          {feedback.type === 'ok' ? <CheckCircle2 size={15} /> : <AlertTriangle size={15} />}
          <span>{feedback.text}</span>
        </div>
      )}

      {/* Live Magnet-Loss & Reconnect Hardware Scan Notification */}
      {showAlert && (
        <div
          className={`alert-banner ${
            isMagnetLost || status?.verification_in_progress || alert?.verification_outcome === 'tampering_detected_changes_found'
              ? 'alert-err'
              : 'alert-ok'
          }`}
          style={{ marginBottom: 14, justifyContent: 'space-between', flexWrap: 'wrap' }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <ShieldAlert size={16} />
            <div>
              <div style={{ fontWeight: 700 }}>
                {isMagnetLost
                  ? 'Physical Tampering Detected — Connection with Magnet Lost'
                  : status?.verification_in_progress
                    ? 'Magnet Reconnected — Running Full Hardware Scan…'
                    : 'Tamper Verification Scan Complete'}
              </div>
              <div style={{ fontSize: 12 }}>
                {isMagnetLost
                  ? 'The enclosure was opened (magnet separated). Reconnect the magnet to automatically run a full hardware verification scan.'
                  : status?.verification_in_progress
                    ? 'Checking all hardware components against the manufacturer baseline. Verification Status: Pending'
                    : alert?.verification_outcome === 'tampering_detected_changes_found'
                      ? `Changes Detected: ${alert.changed_components.join(', ') || 'Hardware modified compared to baseline'}.`
                      : alert?.verification_outcome === 'tampering_detected_no_changes'
                        ? 'Full hardware scan complete: No hardware changes found compared to baseline.'
                        : alert?.verification_outcome === 'hardware_verification_failed'
                          ? 'Hardware verification failed (tamper event retained in history).'
                          : 'Magnet connection lost (enclosure opened).'}
              </div>
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            {onViewVerificationReport && (
              <button type="button" className="btn-secondary" onClick={onViewVerificationReport}>
                <Eye size={13} />
                <span>View Verification Report</span>
              </button>
            )}
            {!isMagnetLost && !status?.verification_in_progress && alert && (
              <button type="button" className="btn-secondary" onClick={() => void handleDismissAlert()} title="Dismiss alert">
                <X size={13} />
              </button>
            )}
          </div>
        </div>
      )}

      {/* Status Grid */}
      <div className="detail-grid" style={{ marginBottom: 14 }}>
        <div className="stat-item">
          <span className="stat-label">Sensor Status</span>
          <span className="stat-value">
            {connMeta.label}
            {status?.active_port ? ` (${status.active_port})` : ''}
          </span>
        </div>
        <div className="stat-item">
          <span className="stat-label">Enclosure Status</span>
          <span className="stat-value">{encMeta.label}</span>
        </div>
        <div className="stat-item">
          <span className="stat-label">Bound Device</span>
          <span className="stat-value mono-val">{status?.device_id || 'Not bound'}</span>
        </div>
        <div className="stat-item">
          <span className="stat-label">Last Signal Received</span>
          <span className="stat-value">{status?.last_seen_at ? new Date(status.last_seen_at).toLocaleTimeString() : '—'}</span>
        </div>
      </div>

      {status?.last_error && (
        <p className="text-muted-sm" style={{ color: 'var(--warning)', marginBottom: 12 }}>
          Sensor notice: {status.last_error}
        </p>
      )}

      {/* Sensor Configuration & COM Port Binding */}
      {allowConfigure && (
        <form onSubmit={handleConfigure} className="claim-box form-stack" style={{ marginBottom: 14 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <strong style={{ fontSize: 13 }}>ESP-12E Continuous Monitoring Setup (115200 baud)</strong>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => void fetchSensorData()}
              disabled={busy}
              style={{ padding: '4px 10px', fontSize: 11 }}
            >
              <RefreshCw size={12} />
              <span>Refresh Ports</span>
            </button>
          </div>

          <div className="form-grid-2">
            <div className="form-field">
              <label>USB Serial / COM Port</label>
              <select value={selectedPort} onChange={(e) => setSelectedPort(e.target.value)}>
                <option value="auto">Auto-Detect ESP-12E USB Port</option>
                {ports.map((p) => (
                  <option key={p.port} value={p.port}>
                    {p.port} — {p.description}{p.likely_esp ? ' (ESP-12E/UART)' : ''}
                  </option>
                ))}
              </select>
            </div>
            <div className="form-field">
              <label>Associated ProductDNA Device</label>
              <input type="text" value={deviceId} readOnly className="mono-val" />
            </div>
          </div>

          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={polarityVerified}
              onChange={(e) => setPolarityVerified(e.target.checked)}
            />
            <span>
              Automatically alert on magnet loss & run full hardware scan when magnet reconnects
            </span>
          </label>

          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={invertedPolarity}
              onChange={(e) => setInvertedPolarity(e.target.checked)}
            />
            <span>
              Invert sensor polarity (check only if your module outputs Sensor: 1 when magnet is near and Sensor: 0 when removed)
            </span>
          </label>

          <div className="form-actions">
            <button type="submit" className="btn-primary-sm" disabled={busy}>
              <Plug size={13} />
              <span>Save Binding & Connect</span>
            </button>
            {status?.configured && (
              <>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={busy || status.connection_status === 'connected'}
                  onClick={() => void handleToggleConnection(true)}
                >
                  <Plug size={13} /> Connect
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={busy || status.connection_status === 'disconnected'}
                  onClick={() => void handleToggleConnection(false)}
                >
                  <Unplug size={13} /> Disconnect
                </button>
              </>
            )}
          </div>
        </form>
      )}

      {/* Recent Physical Tamper Events */}
      <div>
        <div className="sub-section-label">Recent Tamper Events ({tamperEvents.length})</div>
        {tamperEvents.length === 0 ? (
          <div className="all-clean-box small">
            <CheckCircle2 size={16} style={{ color: 'var(--success)' }} />
            <span>No tamper events recorded.</span>
          </div>
        ) : (
          <div className="timeline-list">
            {tamperEvents.slice(0, 8).map((ev) => {
              const outMeta = formatTamperVerificationOutcome(ev);
              const sensorId = ev.sensor_id || ev.metadata?.sensor_id;
              const changed = ev.metadata?.changed_components || [];
              return (
                <div key={ev.id} className="timeline-item">
                  <div className="timeline-top">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                      <strong>{ev.event_type.replace(/_/g, ' ')}</strong>
                      <span className="badge badge-info">Physical Sensor</span>
                    </div>
                    <span className={`badge ${outMeta.badge}`}>{outMeta.label}</span>
                  </div>
                  <div className="timeline-meta">
                    <span>{new Date(ev.detected_at).toLocaleString()}</span>
                    {sensorId && <span>· Sensor: {sensorId}</span>}
                    {ev.sensor_connection_status && <span>· Conn: {ev.sensor_connection_status}</span>}
                    <span>· Source: {ev.source}</span>
                  </div>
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
  );
}
