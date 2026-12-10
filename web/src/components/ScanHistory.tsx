// src/components/ScanHistory.tsx
import { CheckCircle2, AlertTriangle, XCircle } from 'lucide-react';
import type { Scan, TrustScore } from '../types';

interface Props {
  scans: Scan[];
  scores: TrustScore[];
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString('en-GB', {
      day: '2-digit', month: 'short', year: 'numeric',
    });
  } catch {
    return '—';
  }
}

function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString('en-GB', {
      hour: '2-digit', minute: '2-digit',
    });
  } catch {
    return '—';
  }
}

function ScanStatusIcon({ flags }: { flags: Scan['flags'] }) {
  const arr = Array.isArray(flags) ? flags : [];
  const hasCritical = arr.some((f) => f.severity === 'critical');
  const hasWarning  = arr.some((f) => f.severity === 'warning');

  if (hasCritical) return <XCircle size={16} className="status-critical" />;
  if (hasWarning)  return <AlertTriangle size={16} className="status-warning" />;
  return <CheckCircle2 size={16} className="status-ok" />;
}

function scanLabel(flags: Scan['flags']): string {
  const arr = Array.isArray(flags) ? flags : [];
  const hasCritical = arr.some((f) => f.severity === 'critical');
  const hasWarning  = arr.some((f) => f.severity === 'warning');
  if (hasCritical) return 'Critical change detected';
  if (hasWarning)  return 'Hardware change detected';
  if (arr.length === 0) return 'Verified – no changes';
  return 'Changes noted';
}

export function ScanHistory({ scans, scores }: Props) {
  // Build a map: scan index → trust score (by matching created_at order)
  const scoreMap = new Map<string, number>();
  scores.forEach((s) => {
    // Associate by device_id + approximate time
    scoreMap.set(s.created_at, s.score);
  });

  const displayScans = scans.slice(0, 10); // Show latest 10

  return (
    <div className="card">
      <div className="section-label">Scan History</div>
      <div className="scan-list">
        {displayScans.map((scan, i) => {
          // Find nearest trust score by time
          const nearestScore = scores[i]?.score;
          const arr = Array.isArray(scan.flags) ? scan.flags : [];

          return (
            <div key={scan.id} className="scan-item">
              <div className="scan-status-col">
                <ScanStatusIcon flags={scan.flags} />
                {i < displayScans.length - 1 && <div className="scan-line" />}
              </div>
              <div className="scan-details">
                <div className="scan-top">
                  <span className="scan-date">{formatDate(scan.created_at)}</span>
                  <span className="scan-time">{formatTime(scan.created_at)}</span>
                  {nearestScore !== undefined && (
                    <span className="scan-score">Score: {nearestScore}</span>
                  )}
                </div>
                <div className="scan-label">{scanLabel(scan.flags)}</div>
                {arr.length > 0 && (
                  <div className="scan-flags">
                    {arr.slice(0, 3).map((f, j) => (
                      <span key={j} className={`flag-chip flag-${f.severity ?? 'info'}`}>
                        {f.component ?? '?'}
                      </span>
                    ))}
                    {arr.length > 3 && (
                      <span className="flag-chip flag-more">+{arr.length - 3} more</span>
                    )}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
