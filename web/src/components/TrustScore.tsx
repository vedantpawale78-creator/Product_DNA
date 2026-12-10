// src/components/TrustScore.tsx
import { ShieldCheck, ShieldAlert, ShieldX, ShieldOff } from 'lucide-react';
import type { TrustScore as TrustScoreType } from '../types';

interface Props {
  trustScore: TrustScoreType;
}

function getScoreClass(score: number): string {
  if (score >= 90) return 'score-excellent';
  if (score >= 75) return 'score-good';
  if (score >= 55) return 'score-fair';
  if (score >= 35) return 'score-poor';
  return 'score-critical';
}

function ScoreIcon({ score }: { score: number }) {
  if (score >= 90) return <ShieldCheck size={32} />;
  if (score >= 55) return <ShieldAlert size={32} />;
  if (score >= 35) return <ShieldX size={32} />;
  return <ShieldOff size={32} />;
}

function getHealthLabel(health: string | undefined): string {
  const map: Record<string, string> = {
    Excellent: 'Excellent',
    Good: 'Good',
    Fair: 'Fair',
    Poor: 'Poor',
    Critical: 'Critical',
  };
  return map[health ?? ''] ?? 'Unknown';
}

function plainBadgeMeta(badge?: string): { label: string; cls: string } {
  switch (badge) {
    case 'verified_original':
      return { label: 'Verified Original', cls: 'badge-success' };
    case 'authorized_upgrade':
      return { label: 'Authorized Upgrade', cls: 'badge-info' };
    default:
      return { label: 'Needs Inspection', cls: 'badge-warning' };
  }
}

export function TrustScore({ trustScore }: Props) {
  const score = trustScore.score ?? 0;
  const cls = getScoreClass(score);
  const analysis = trustScore.analysis ?? {};
  const health = analysis.health_status;
  const plain = analysis.plain_summary;
  const badgeInfo = plainBadgeMeta(plain?.badge);

  // Arc gauge
  const radius = 54;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference - (score / 100) * circumference;

  return (
    <div className="card trust-card">
      {plain && (
        <div className="plain-verdict-box">
          <div className="plain-verdict-top">
            <span className="section-label">Buyer Verdict</span>
            <span className={`badge ${badgeInfo.cls}`}>{badgeInfo.label}</span>
          </div>
          <p className="plain-verdict-text">{plain.summary}</p>
        </div>
      )}

      <div className="trust-header">
        <div className={`score-icon ${cls}`}>
          <ScoreIcon score={score} />
        </div>
        <div>
          <div className="section-label">Trust Score</div>
          <div className={`score-number ${cls}`}>
            {score} <span className="score-of">/ 100</span>
          </div>
          <div className={`health-badge ${cls}`}>{getHealthLabel(health)}</div>
        </div>

        {/* SVG gauge */}
        <div className="gauge-wrap">
          <svg viewBox="0 0 128 128" className="gauge-svg">
            <circle
              cx="64" cy="64" r={radius}
              fill="none"
              stroke="rgba(255,255,255,0.06)"
              strokeWidth="10"
            />
            <circle
              cx="64" cy="64" r={radius}
              fill="none"
              className={`gauge-arc ${cls}`}
              strokeWidth="10"
              strokeLinecap="round"
              strokeDasharray={circumference}
              strokeDashoffset={dashOffset}
              transform="rotate(-90 64 64)"
            />
            <text x="64" y="68" textAnchor="middle" className="gauge-text">{score}</text>
          </svg>
        </div>
      </div>

      {/* Summary */}
      {analysis.summary && (
        <p className="trust-summary">{analysis.summary}</p>
      )}

      {/* Why this score? (collapsed beneath plain summary) */}
      {Array.isArray(trustScore.breakdown) && trustScore.breakdown.length > 0 && (
        <details className="breakdown-collapsible">
          <summary>Why this score? ({trustScore.breakdown.length} factor{trustScore.breakdown.length === 1 ? '' : 's'})</summary>
          <div className="breakdown-list" style={{ marginTop: 10 }}>
            {trustScore.breakdown.map((item, i) => (
              <div key={i} className="breakdown-item">
                <span className="breakdown-factor">{item.factor}</span>
                <span className={`breakdown-points ${item.points < 0 ? 'neg' : 'zero'}`}>
                  {item.points === 0 ? '+0' : item.points}
                </span>
                <p className="breakdown-reason">{item.reason}</p>
              </div>
            ))}
          </div>
        </details>
      )}

      {/* RUL */}
      {trustScore.rul_months !== null && trustScore.rul_months !== undefined && (
        <div className="rul-section">
          <span className="rul-label">Remaining Useful Life (est.)</span>
          <span className="rul-value">{trustScore.rul_months} months</span>
        </div>
      )}

      {/* Recommendations */}
      {Array.isArray(analysis.maintenance_recommendations) &&
        analysis.maintenance_recommendations.length > 0 && (
          <div className="recs-section">
            <div className="recs-title">Recommendations</div>
            <ul className="recs-list">
              {analysis.maintenance_recommendations.map((rec, i) => (
                <li key={i}>{rec}</li>
              ))}
            </ul>
          </div>
        )}

      {/* Suspicious patterns */}
      {Array.isArray(analysis.suspicious_patterns) &&
        analysis.suspicious_patterns.length > 0 && (
          <div className="suspicious-section">
            <div className="suspicious-title">⚠ Suspicious Patterns</div>
            <ul className="suspicious-list">
              {analysis.suspicious_patterns.map((p, i) => (
                <li key={i}>{p}</li>
              ))}
            </ul>
          </div>
        )}
    </div>
  );
}
