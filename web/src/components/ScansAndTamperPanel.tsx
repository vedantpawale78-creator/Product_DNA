// src/components/ScansAndTamperPanel.tsx
import {
  Activity,
  Zap,
  CheckCircle2,
  AlertTriangle,
  Cpu,
} from 'lucide-react';
import { canRunScan } from '../lib/supabase';
import type { Scan, TamperEvent, UserProfile } from '../types';
import { PhysicalTamperSection } from './PhysicalTamperSection';

interface Props {
  deviceId: string;
  scans: Scan[];
  tamperEvents: TamperEvent[];
  profile: UserProfile | null;
  accessToken: string | null;
  scanning: boolean;
  onTriggerScan: () => Promise<void>;
  onRefresh: () => Promise<void>;
  onViewVerificationReport?: () => void;
}

export function ScansAndTamperPanel({
  deviceId,
  scans,
  tamperEvents,
  profile,
  accessToken,
  scanning,
  onTriggerScan,
  onRefresh,
  onViewVerificationReport,
}: Props) {
  const allowActions = !profile || canRunScan(profile.role);

  return (
    <div className="dash">
      {/* Physical ESP-12E Tamper Sensor Section */}
      <PhysicalTamperSection
        deviceId={deviceId}
        accessToken={accessToken}
        tamperEvents={tamperEvents}
        allowConfigure={allowActions}
        onRefresh={onRefresh}
        onViewVerificationReport={onViewVerificationReport}
      />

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
