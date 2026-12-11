// src/components/PredictiveMaintenancePanel.tsx
import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  Battery,
  Brain,
  CheckCircle2,
  Clock,
  Cpu,
  FileText,
  Gauge,
  HardDrive,
  MemoryStick,
  Monitor,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  TrendingDown,
  Wrench,
} from 'lucide-react';
import { AGENT_API_URL, getErrorMessage, supabase } from '../lib/supabase';
import type {
  ComponentPrediction,
  Device,
  DeviceHealthHistoryRow,
  DiagnosticReportRecord,
  JevDecisionResult,
  MaintenanceRecommendation,
  PredictiveMaintenancePayload,
  TrustScore,
  UserProfile,
} from '../types';

export interface PredictivePreviewData {
  predictive_maintenance: PredictiveMaintenancePayload;
  jev_decisions: JevDecisionResult | null;
  recommendations: MaintenanceRecommendation[];
  diagnostic_report: DiagnosticReportRecord | null;
  llm_configured?: boolean;
}

interface Props {
  device: Device;
  profile: UserProfile | null;
  accessToken: string | null;
  latestScore: TrustScore | null;
  onRefresh: () => Promise<void>;
  previewData?: PredictivePreviewData | null;
}

type ChartMetricKey =
  | 'battery_health_pct'
  | 'ssd_wear_pct'
  | 'health_score'
  | 'temperatures'
  | 'trust_score'
  | 'degradation_trends';

function riskBadgeClass(risk?: string | null): string {
  switch ((risk || '').toLowerCase()) {
    case 'low':
      return 'badge-success';
    case 'moderate':
    case 'elevated':
      return 'badge-warning';
    case 'high':
    case 'critical':
      return 'badge-danger';
    default:
      return 'badge-muted';
  }
}

function priorityBadgeClass(prio?: string | null): string {
  switch ((prio || '').toLowerCase()) {
    case 'critical':
    case 'high':
      return 'badge-danger';
    case 'medium':
      return 'badge-warning';
    case 'low':
      return 'badge-success';
    default:
      return 'badge-info';
  }
}

function componentIcon(ctype: string) {
  switch (ctype) {
    case 'battery':
      return <Battery size={15} />;
    case 'ssd':
    case 'storage':
      return <HardDrive size={15} />;
    case 'cpu':
      return <Cpu size={15} />;
    case 'gpu':
      return <Monitor size={15} />;
    case 'ram':
      return <MemoryStick size={15} />;
    default:
      return <Activity size={15} />;
  }
}

interface SeriesLine {
  label: string;
  color: string;
  unit: string;
  points: Array<{ xLabel: string; value: number }>;
}

function InteractiveSvgChart({
  title,
  subtitle,
  series,
  yDomain,
}: {
  title: string;
  subtitle: string;
  series: SeriesLine[];
  yDomain?: [number, number];
}) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const nonEmptySeries = series.filter((s) => s.points.length > 0);
  if (nonEmptySeries.length === 0) {
    return (
      <div className="pm-chart-empty">
        <Activity size={20} style={{ opacity: 0.4 }} />
        <div>
          <strong>{title}</strong>
          <p className="text-muted-sm">No measured telemetry recorded for this chart yet.</p>
        </div>
      </div>
    );
  }

  const allVals = nonEmptySeries.flatMap((s) => s.points.map((p) => p.value));
  const minVal = yDomain ? yDomain[0] : Math.floor(Math.min(...allVals) * 0.9);
  const maxVal = yDomain ? yDomain[1] : Math.ceil(Math.max(...allVals, minVal + 1) * 1.05);
  const spanY = Math.max(1, maxVal - minVal);

  const w = 620;
  const h = 210;
  const padL = 42;
  const padR = 16;
  const padT = 16;
  const padB = 28;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;

  const primary = nonEmptySeries[0];
  const nPts = primary.points.length;

  const mapX = (idx: number, total: number) =>
    total <= 1 ? padL + plotW / 2 : padL + (idx / (total - 1)) * plotW;
  const mapY = (val: number) =>
    padT + plotH - ((Math.min(maxVal, Math.max(minVal, val)) - minVal) / spanY) * plotH;

  return (
    <div className="pm-chart-wrap">
      <div className="pm-chart-head">
        <div>
          <div className="pm-chart-title">{title}</div>
          <div className="text-muted-sm">{subtitle}</div>
        </div>
        <div className="pm-chart-legend">
          {nonEmptySeries.map((s) => (
            <span key={s.label} className="pm-legend-item">
              <span className="pm-legend-dot" style={{ background: s.color }} />
              {s.label}
            </span>
          ))}
        </div>
      </div>

      <svg viewBox={`0 0 ${w} ${h}`} className="pm-svg-chart" role="img" aria-label={title}>
        {[0, 0.25, 0.5, 0.75, 1].map((t) => {
          const y = padT + plotH * (1 - t);
          const tickVal = Math.round(minVal + spanY * t);
          return (
            <g key={t}>
              <line x1={padL} y1={y} x2={w - padR} y2={y} stroke="rgba(255,255,255,0.06)" strokeDasharray="3 3" />
              <text x={padL - 8} y={y + 4} textAnchor="end" fill="#6b7280" fontSize="10">
                {tickVal}
              </text>
            </g>
          );
        })}

        {nonEmptySeries.map((s) => {
          const coords = s.points.map((p, idx) => ({
            x: mapX(idx, s.points.length),
            y: mapY(p.value),
            ...p,
          }));
          const pathD = coords.map((c, idx) => `${idx === 0 ? 'M' : 'L'} ${c.x} ${c.y}`).join(' ');
          return (
            <g key={s.label}>
              {coords.length > 1 && (
                <path d={pathD} fill="none" stroke={s.color} strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
              )}
              {coords.map((c, idx) => (
                <g key={idx}>
                  <circle
                    cx={c.x}
                    cy={c.y}
                    r={hoverIdx === idx ? 5.5 : 3.5}
                    fill={s.color}
                    stroke="#07090f"
                    strokeWidth="1.5"
                    onMouseEnter={() => setHoverIdx(idx)}
                    onMouseLeave={() => setHoverIdx(null)}
                    style={{ cursor: 'pointer' }}
                  />
                </g>
              ))}
            </g>
          );
        })}

        {nPts > 0 && (
          <>
            <text x={mapX(0, nPts)} y={h - 6} textAnchor="start" fill="#6b7280" fontSize="10">
              {primary.points[0].xLabel}
            </text>
            {nPts > 1 && (
              <text x={mapX(nPts - 1, nPts)} y={h - 6} textAnchor="end" fill="#6b7280" fontSize="10">
                {primary.points[nPts - 1].xLabel}
              </text>
            )}
          </>
        )}
      </svg>

      {hoverIdx !== null && primary.points[hoverIdx] && (
        <div className="pm-chart-tooltip">
          <span className="mono-val">{primary.points[hoverIdx].xLabel}</span>
          {nonEmptySeries.map((s) =>
            s.points[hoverIdx] ? (
              <span key={s.label} style={{ color: s.color }}>
                {s.label}: <strong>{s.points[hoverIdx].value}{s.unit}</strong>
              </span>
            ) : null
          )}
        </div>
      )}
    </div>
  );
}

export function PredictiveMaintenancePanel({
  device,
  profile,
  accessToken,
  latestScore,
  onRefresh,
  previewData,
}: Props) {
  const isPreview = Boolean(previewData);
  const [loading, setLoading] = useState(!previewData);
  const [analyzing, setAnalyzing] = useState(false);
  const [agentOnline, setAgentOnline] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [pmPayload, setPmPayload] = useState<PredictiveMaintenancePayload | null>(
    previewData?.predictive_maintenance ?? null
  );
  const [jevDecisions, setJevDecisions] = useState<JevDecisionResult | null>(
    previewData?.jev_decisions ?? null
  );
  const [recommendations, setRecommendations] = useState<MaintenanceRecommendation[]>(
    previewData?.recommendations ?? []
  );
  const [activeReport, setActiveReport] = useState<DiagnosticReportRecord | null>(
    previewData?.diagnostic_report ?? null
  );
  const [reportHistory, setReportHistory] = useState<DiagnosticReportRecord[]>(
    previewData?.diagnostic_report ? [previewData.diagnostic_report] : []
  );
  const [llmConfigured, setLlmConfigured] = useState(Boolean(previewData?.llm_configured));
  const [selectedChart, setSelectedChart] = useState<ChartMetricKey>('battery_health_pct');

  const fetchFromSupabaseFallback = useCallback(async () => {
    const [histRes, recRes, repRes] = await Promise.all([
      supabase
        .from('device_health_history')
        .select('*')
        .eq('device_id', device.device_id)
        .order('recorded_at', { ascending: true })
        .limit(120),
      supabase
        .from('maintenance_recommendations')
        .select('*')
        .eq('device_id', device.device_id)
        .order('created_at', { ascending: false })
        .limit(30),
      supabase
        .from('diagnostic_reports')
        .select('*')
        .eq('device_id', device.device_id)
        .order('created_at', { ascending: false })
        .limit(15),
    ]);

    const historyRows = (histRes.data || []) as DeviceHealthHistoryRow[];
    const recRows = (recRes.data || []) as MaintenanceRecommendation[];
    const repRows = (repRes.data || []) as DiagnosticReportRecord[];

    setRecommendations(recRows);
    setReportHistory(repRows);
    if (repRows.length > 0) setActiveReport(repRows[0]);
    setPmPayload((prev) =>
      prev
        ? { ...prev, history: historyRows, history_count: historyRows.length }
        : {
            device_id: device.device_id,
            history_count: historyRows.length,
            history: historyRows,
            current_metrics: {},
            available_signals: {},
            anomaly_detection: {
              status: historyRows.length < 3 ? 'insufficient_data' : 'normal',
              is_anomalous: false,
              anomaly_score: null,
              method: 'offline_cache',
              anomalous_signals: [],
              confirmed_failure: false,
              summary: 'Local Python predictive engine offline; showing stored Supabase history.',
            },
            degradation_fingerprint: {
              device_id: device.device_id,
              classification: repRows[0]?.degradation_status || 'Insufficient historical data',
              history_count: historyRows.length,
              observation_span_months: 0,
              rates: {
                battery_degradation_rate_per_month: null,
                battery_cycle_rate_per_month: null,
                ssd_wear_rate_per_month: null,
                health_score_slope_per_month: null,
              },
              replacement_events_count: 0,
              reasons: ['Connect local Python API server (port 8787) to recompute live ML & Jev analysis.'],
            },
            rul_prediction: {
              overall_device_health: latestScore?.health_score ?? repRows[0]?.health_score ?? 0,
              estimated_rul_months: latestScore?.rul_months ?? repRows[0]?.overall_rul_months ?? null,
              expected_health_3m: null,
              expected_health_6m: null,
              expected_health_12m: null,
              overall_failure_risk: null,
              risk_category: 'unknown',
              model_source: 'rule_based_estimation',
              model_name: 'Stored Supabase Snapshot',
              model_version: 'offline',
            },
            component_predictions: [],
            model_status: {
              ml_ready: false,
              active_mode: repRows[0]?.prediction_mode || 'initial_estimation',
              mode_label: 'Mode A: Initial Estimation (Local Agent Offline)',
              model_name: 'ProductDNA Heuristic Estimator',
              model_version: '1.0.0-mode-a',
              last_trained_at: null,
              training_samples: historyRows.length,
              labelled_failures: 0,
              min_required_samples: 50,
              min_required_failures: 10,
              validation_metrics: null,
              is_synthetic_model: false,
              reasons: ['Local Python agent API offline; start diagnostic_agent/api_server.py for live inference.'],
            },
          }
    );
  }, [device.device_id, latestScore]);

  const loadPredictiveData = useCallback(async () => {
    if (previewData) {
      setPmPayload(previewData.predictive_maintenance);
      setJevDecisions(previewData.jev_decisions);
      setRecommendations(previewData.recommendations || []);
      setActiveReport(previewData.diagnostic_report);
      setReportHistory(previewData.diagnostic_report ? [previewData.diagnostic_report] : []);
      setLlmConfigured(Boolean(previewData.llm_configured));
      setAgentOnline(true);
      setLoading(false);
      return;
    }
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/api/predictive-maintenance/${encodeURIComponent(device.device_id)}`, {
        headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
        signal: AbortSignal.timeout(20000),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok || !body.ok) {
        throw new Error(body.error || `API returned HTTP ${res.status}`);
      }
      setAgentOnline(true);
      setPmPayload(body.predictive_maintenance as PredictiveMaintenancePayload);
      setJevDecisions((body.jev_decisions || null) as JevDecisionResult | null);
      setRecommendations((body.recommendations || []) as MaintenanceRecommendation[]);
      const histReports = (body.report_history || []) as DiagnosticReportRecord[];
      const latestRep = (body.diagnostic_report || histReports[0] || null) as DiagnosticReportRecord | null;
      setReportHistory(histReports.length > 0 ? histReports : latestRep ? [latestRep] : []);
      setActiveReport(latestRep);
      setLlmConfigured(Boolean(body.llm_configured));
    } catch (err: unknown) {
      setAgentOnline(false);
      setErrorMsg(getErrorMessage(err, 'Local predictive engine unreachable. Showing persisted Supabase records.'));
      await fetchFromSupabaseFallback();
    } finally {
      setLoading(false);
    }
  }, [device.device_id, accessToken, fetchFromSupabaseFallback, previewData]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadPredictiveData();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [loadPredictiveData]);

  const handleRunAnalysis = async () => {
    if (analyzing) return;
    setAnalyzing(true);
    setFeedback(null);
    try {
      const res = await fetch(
        `${AGENT_API_URL}/api/predictive-maintenance/analyze/${encodeURIComponent(device.device_id)}`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
          },
          body: JSON.stringify({ record_history: false }),
          signal: AbortSignal.timeout(30000),
        }
      );
      const body = await res.json().catch(() => ({}));
      if (!res.ok || !body.ok) {
        throw new Error(body.error || 'Analysis failed.');
      }
      setFeedback('Predictive maintenance analysis, Jev decisions, and diagnostic report updated.');
      await loadPredictiveData();
      await onRefresh();
    } catch (err: unknown) {
      setFeedback(`Analysis failed: ${getErrorMessage(err)}`);
    } finally {
      setAnalyzing(false);
    }
  };

  const handleUpdateRecStatus = async (recId: string | undefined, status: string) => {
    if (!recId) return;
    try {
      const res = await fetch(`${AGENT_API_URL}/api/maintenance-recommendations/${encodeURIComponent(recId)}/status`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        },
        body: JSON.stringify({ status }),
        signal: AbortSignal.timeout(10000),
      });
      if (res.ok) {
        await loadPredictiveData();
      }
    } catch {
      // Ignore transient errors
    }
  };

  const history = useMemo(() => pmPayload?.history || [], [pmPayload]);
  const rul = pmPayload?.rul_prediction;
  const deg = pmPayload?.degradation_fingerprint;
  const anomaly = pmPayload?.anomaly_detection;
  const components: ComponentPrediction[] = pmPayload?.component_predictions || [];
  const modelStatus = pmPayload?.model_status;

  const chartSeries: { title: string; subtitle: string; series: SeriesLine[]; domain?: [number, number] } = useMemo(() => {
    const fmtDate = (iso: string) => {
      try {
        return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
      } catch {
        return iso.slice(0, 10);
      }
    };

    if (selectedChart === 'battery_health_pct') {
      return {
        title: 'Battery Health Over Time',
        subtitle: 'Measured full-charge capacity vs design capacity (%)',
        domain: [0, 100],
        series: [
          {
            label: 'Battery Health %',
            color: '#22d3a0',
            unit: '%',
            points: history
              .filter((h) => h.battery_health_pct != null)
              .map((h) => ({ xLabel: fmtDate(h.recorded_at), value: Number(h.battery_health_pct) })),
          },
        ],
      };
    }
    if (selectedChart === 'ssd_wear_pct') {
      return {
        title: 'SSD Wear & Storage Usage Over Time',
        subtitle: 'Measured SMART wear % and disk fill %',
        domain: [0, 100],
        series: [
          {
            label: 'SSD Wear %',
            color: '#f59e0b',
            unit: '%',
            points: history
              .filter((h) => h.ssd_wear_pct != null)
              .map((h) => ({ xLabel: fmtDate(h.recorded_at), value: Number(h.ssd_wear_pct) })),
          },
          {
            label: 'Storage Fill %',
            color: '#4f8ef7',
            unit: '%',
            points: history
              .filter((h) => h.storage_usage_pct != null)
              .map((h) => ({ xLabel: fmtDate(h.recorded_at), value: Number(h.storage_usage_pct) })),
          },
        ],
      };
    }
    if (selectedChart === 'health_score') {
      return {
        title: 'Overall Device Health Score Over Time',
        subtitle: 'Measured composite physical health score (0–100)',
        domain: [0, 100],
        series: [
          {
            label: 'Health Score',
            color: '#4f8ef7',
            unit: '/100',
            points: history
              .filter((h) => h.health_score != null)
              .map((h) => ({ xLabel: fmtDate(h.recorded_at), value: Number(h.health_score) })),
          },
        ],
      };
    }
    if (selectedChart === 'temperatures') {
      return {
        title: 'CPU & GPU Temperature Trends',
        subtitle: 'Measured thermal readings (°C) when exposed by hardware sensors',
        domain: [20, 110],
        series: [
          {
            label: 'CPU Temp',
            color: '#f43f5e',
            unit: '°C',
            points: history
              .filter((h) => h.cpu_temperature != null)
              .map((h) => ({ xLabel: fmtDate(h.recorded_at), value: Number(h.cpu_temperature) })),
          },
          {
            label: 'GPU Temp',
            color: '#a855f7',
            unit: '°C',
            points: history
              .filter((h) => h.gpu_temperature != null)
              .map((h) => ({ xLabel: fmtDate(h.recorded_at), value: Number(h.gpu_temperature) })),
          },
        ],
      };
    }
    if (selectedChart === 'trust_score') {
      return {
        title: 'Hardware Trust Score History',
        subtitle: 'Deterministic baseline integrity & tamper verification score (0–100)',
        domain: [0, 100],
        series: [
          {
            label: 'Trust Score',
            color: '#22d3a0',
            unit: '/100',
            points: history
              .filter((h) => h.trust_score != null)
              .map((h) => ({ xLabel: fmtDate(h.recorded_at), value: Number(h.trust_score) })),
          },
        ],
      };
    }
    // degradation_trends
    return {
      title: 'Component Degradation Trends',
      subtitle: 'Battery capacity vs CPU/Memory utilization across scans',
      domain: [0, 100],
      series: [
        {
          label: 'Battery Health %',
          color: '#22d3a0',
          unit: '%',
          points: history
            .filter((h) => h.battery_health_pct != null)
            .map((h) => ({ xLabel: fmtDate(h.recorded_at), value: Number(h.battery_health_pct) })),
        },
        {
          label: 'Memory Util %',
          color: '#4f8ef7',
          unit: '%',
          points: history
            .filter((h) => h.memory_utilization != null)
            .map((h) => ({ xLabel: fmtDate(h.recorded_at), value: Number(h.memory_utilization) })),
        },
      ],
    };
  }, [history, selectedChart]);

  if (loading) {
    return (
      <div className="card">
        <div className="placeholder-center">Loading AI Predictive Maintenance & Jev Decision Engine…</div>
      </div>
    );
  }

  const trustVal = latestScore?.score ?? history[history.length - 1]?.trust_score ?? null;
  const healthVal = rul?.overall_device_health ?? latestScore?.health_score ?? null;

  return (
    <div className="dash">
      {/* Top Action & Status Bar */}
      <div className="card card-full pm-toolbar">
        <div className="pm-toolbar-left">
          <div className="section-header" style={{ marginBottom: 4 }}>
            <span className="section-icon"><Brain size={16} /></span>
            <span>AI Predictive Maintenance & Decision Intelligence</span>
          </div>
          <div className="pm-badges-row">
            <span className={`badge ${modelStatus?.ml_ready ? 'badge-success' : 'badge-info'}`}>
              {modelStatus?.ml_ready ? 'Mode B: Trained ML Active' : 'Mode A: Initial Estimation'}
            </span>
            <span className={`badge ${jevDecisions?.jev_available ? 'badge-success' : 'badge-warning'}`}>
              {jevDecisions?.jev_available ? 'Jev Decision Engine: Online' : 'Jev: Deterministic Fallback'}
            </span>
            <span className={`badge ${agentOnline ? 'badge-success' : 'badge-muted'}`}>
              {agentOnline ? 'Local Agent: Connected' : 'Local Agent: Offline Cache'}
            </span>
            {isPreview && (
              <span className="badge badge-warning">
                Live Local Preview (Unregistered — Not Saved to History)
              </span>
            )}
            {deg && (
              <span
                className={`badge ${
                  deg.classification === 'Abnormal degradation'
                    ? 'badge-danger'
                    : deg.classification === 'Accelerated degradation'
                      ? 'badge-warning'
                      : deg.classification === 'Normal degradation'
                        ? 'badge-success'
                        : 'badge-muted'
                }`}
              >
                {deg.classification}
              </span>
            )}
          </div>
        </div>
        {!isPreview && (
          <div className="pm-toolbar-actions">
            <button
              type="button"
              className="btn-primary"
              onClick={handleRunAnalysis}
              disabled={analyzing || !profile}
            >
              <Sparkles size={14} className={analyzing ? 'spin' : ''} />
              <span>{analyzing ? 'Analyzing…' : 'Run AI Predictive Analysis'}</span>
            </button>
            <button type="button" className="btn-secondary" onClick={() => loadPredictiveData()}>
              <RefreshCw size={14} />
              <span>Refresh</span>
            </button>
          </div>
        )}
      </div>

      {errorMsg && (
        <div className="alert-banner alert-err">
          <AlertTriangle size={15} />
          <span>{errorMsg}</span>
        </div>
      )}

      {feedback && (
        <div className="alert-banner alert-ok">
          <CheckCircle2 size={15} />
          <span>{feedback}</span>
        </div>
      )}

      {/* A. PREDICTIVE OVERVIEW */}
      <div className="pm-kpi-grid">
        <div className="card pm-kpi-card">
          <div className="pm-kpi-label"><Gauge size={13} /> Device Health Score</div>
          <div className="pm-kpi-value">{healthVal != null ? `${healthVal}/100` : '—'}</div>
          <div className="text-muted-sm">Measured physical telemetry</div>
        </div>
        <div className="card pm-kpi-card">
          <div className="pm-kpi-label"><ShieldCheck size={13} /> Trust Score</div>
          <div className="pm-kpi-value">{trustVal != null ? `${trustVal}/100` : '—'}</div>
          <div className="text-muted-sm">Layer 1 deterministic integrity</div>
        </div>
        <div className="card pm-kpi-card">
          <div className="pm-kpi-label"><Clock size={13} /> Estimated RUL</div>
          <div className="pm-kpi-value">
            {rul?.estimated_rul_months != null ? `~${rul.estimated_rul_months} mos` : 'Insufficient Data'}
          </div>
          <div className="text-muted-sm">
            {rul?.uncertainty?.lower_months != null
              ? `Range: ${rul.uncertainty.lower_months}–${rul.uncertainty.upper_months} mos`
              : 'Collect wear history'}
          </div>
        </div>
        <div className="card pm-kpi-card">
          <div className="pm-kpi-label"><AlertCircle size={13} /> Overall Failure Risk</div>
          <div className="pm-kpi-value" style={{ textTransform: 'capitalize' }}>
            {rul?.risk_category || 'unknown'}
          </div>
          <div className="text-muted-sm">
            {rul?.overall_failure_risk != null ? `Index: ${(rul.overall_failure_risk * 100).toFixed(0)}%` : 'Heuristic estimate'}
          </div>
        </div>
        <div className="card pm-kpi-card">
          <div className="pm-kpi-label"><Wrench size={13} /> Maintenance Priority</div>
          <div className="pm-kpi-value" style={{ fontSize: 16, textTransform: 'capitalize' }}>
            {(jevDecisions?.highest_priority || 'routine_monitoring').replace(/_/g, ' ')}
          </div>
          <div className="text-muted-sm">
            {jevDecisions?.jev_available ? 'Jev System One decision' : 'Deterministic fallback'}
          </div>
        </div>
        <div className="card pm-kpi-card">
          <div className="pm-kpi-label"><Brain size={13} /> ML Model Status</div>
          <div className="pm-kpi-value" style={{ fontSize: 16 }}>
            {modelStatus?.ml_ready ? 'ML Active' : 'Initial Mode'}
          </div>
          <div className="text-muted-sm">
            {modelStatus?.training_samples ?? 0}/{modelStatus?.min_required_samples ?? 50} real scans
          </div>
        </div>
      </div>

      {/* B. COMPONENT HEALTH DASHBOARD */}
      <div className="card card-full">
        <div className="section-header">
          <span className="section-icon"><Cpu size={16} /></span>
          <span>Component-Level Predictive Health</span>
        </div>
        {components.length === 0 ? (
          <div className="empty-inline">Run a verification scan or AI Predictive Analysis to inspect component predictions.</div>
        ) : (
          <div className="pm-component-grid">
            {components.map((c) => (
              <div key={c.component_type} className="pm-comp-card">
                <div className="pm-comp-top">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    {componentIcon(c.component_type)}
                    <strong style={{ textTransform: 'uppercase' }}>{c.component_type}</strong>
                  </div>
                  <span className={`badge ${riskBadgeClass(c.risk_level)}`}>
                    {c.risk_level === 'unavailable' ? 'Unavailable' : `${c.risk_level} risk`}
                  </span>
                </div>

                <div className="pm-comp-status">{c.status}</div>

                <div className="pm-comp-metrics">
                  <div>
                    <span className="stat-label">Current Health</span>
                    <span className="stat-value">
                      {c.current_health != null ? `${c.current_health}%` : 'Unavailable'}
                    </span>
                  </div>
                  <div>
                    <span className="stat-label">Failure Risk</span>
                    <span className="stat-value">
                      {c.failure_probability != null ? `${(c.failure_probability * 100).toFixed(1)}%` : 'Monitoring Only'}
                    </span>
                  </div>
                </div>

                <div className="pm-comp-detail">
                  <div><strong>Degradation:</strong> {c.historical_degradation}</div>
                  <div><strong>Forecast:</strong> {c.predicted_future_condition}</div>
                  <div><strong>Interval:</strong> {c.recommended_monitoring_interval}</div>
                  <div><strong>Action:</strong> {c.recommended_action}</div>
                </div>

                {c.unavailable_signals && c.unavailable_signals.length > 0 && (
                  <div className="pm-unavail-note">
                    Unavailable signals: {c.unavailable_signals.join(', ')}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* C. HISTORICAL HEALTH ANALYTICS & D. FUTURE HEALTH PREDICTION */}
      <div className="dash-row">
        <div className="card" style={{ flex: 1.45 }}>
          <div className="section-header" style={{ justifyContent: 'space-between' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className="section-icon"><TrendingDown size={16} /></span>
              <span>Historical Health Analytics ({history.length} snapshots)</span>
            </div>
          </div>

          <div className="pm-chart-tabs">
            {(
              [
                ['battery_health_pct', 'Battery Health'],
                ['ssd_wear_pct', 'SSD Wear'],
                ['health_score', 'Device Health'],
                ['temperatures', 'CPU / GPU Temps'],
                ['trust_score', 'Trust Score'],
                ['degradation_trends', 'Degradation Trends'],
              ] as Array<[ChartMetricKey, string]>
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                className={`btn-secondary pm-tab-btn ${selectedChart === key ? 'tab-active' : ''}`}
                onClick={() => setSelectedChart(key)}
              >
                {label}
              </button>
            ))}
          </div>

          <InteractiveSvgChart
            title={chartSeries.title}
            subtitle={chartSeries.subtitle}
            series={chartSeries.series}
            yDomain={chartSeries.domain}
          />

          {deg && (
            <div className="pm-fingerprint-box">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                <strong>Hardware Degradation Fingerprint: {deg.classification}</strong>
                <span className="text-muted-sm">Span: {deg.observation_span_months} months</span>
              </div>
              <div className="pm-rates-row">
                <span>
                  Battery Rate:{' '}
                  <strong>
                    {deg.rates.battery_degradation_rate_per_month != null
                      ? `${deg.rates.battery_degradation_rate_per_month}%/mo`
                      : 'Unavailable'}
                  </strong>
                </span>
                <span>
                  SSD Wear Rate:{' '}
                  <strong>
                    {deg.rates.ssd_wear_rate_per_month != null ? `${deg.rates.ssd_wear_rate_per_month}%/mo` : 'Unavailable'}
                  </strong>
                </span>
                <span>
                  Anomaly:{' '}
                  <strong>{anomaly?.status || 'insufficient_data'}</strong>
                </span>
              </div>
              {deg.reasons?.length > 0 && (
                <p className="text-muted-sm" style={{ marginTop: 6 }}>{deg.reasons.join(' ')}</p>
              )}
            </div>
          )}
        </div>

        {/* D. FUTURE HEALTH PREDICTION */}
        <div className="card" style={{ flex: 0.95 }}>
          <div className="section-header">
            <span className="section-icon"><Clock size={16} /></span>
            <span>Future Health Prediction</span>
          </div>

          <div className="pm-forecast-list">
            <div className="pm-forecast-row">
              <div>
                <strong>Current Health</strong>
                <div className="text-muted-sm">Measured snapshot</div>
              </div>
              <span className="badge badge-success">{healthVal != null ? `${healthVal}/100` : '—'}</span>
            </div>

            {(['3m', '6m', '12m'] as const).map((horizon) => {
              const proj = rul?.future_health_projections?.[horizon];
              const val =
                proj?.predicted_health ??
                (horizon === '3m'
                  ? rul?.expected_health_3m
                  : horizon === '6m'
                    ? rul?.expected_health_6m
                    : rul?.expected_health_12m);
              return (
                <div key={horizon} className="pm-forecast-row">
                  <div>
                    <strong>{horizon.toUpperCase()} Predicted Health</strong>
                    <div className="text-muted-sm">
                      {proj ? `Interval: ${proj.lower_bound}–${proj.upper_bound}/100 (${proj.basis.replace('_', ' ')})` : 'Estimated trajectory'}
                    </div>
                  </div>
                  <span className="badge badge-info">{val != null ? `~${val}/100` : 'Unavailable'}</span>
                </div>
              );
            })}

            <div className="pm-forecast-row">
              <div>
                <strong>Estimated Overall RUL</strong>
                <div className="text-muted-sm">
                  Source: {(rul?.model_source || 'rule_based_estimation').replace(/_/g, ' ')}
                </div>
              </div>
              <span className="badge badge-purple">
                {rul?.estimated_rul_months != null ? `~${rul.estimated_rul_months} mos` : 'Unavailable'}
              </span>
            </div>
          </div>

          {rul?.repairability_note && (
            <div className="pm-note-box" style={{ marginTop: 12 }}>
              <strong>Repairability Context:</strong> {rul.repairability_note}
            </div>
          )}
          {rul?.limitations && rul.limitations.length > 0 && (
            <ul className="pm-limitations-list">
              {rul.limitations.map((lim, idx) => (
                <li key={idx}>{lim}</li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* E. AI MAINTENANCE RECOMMENDATIONS & JEV DECISIONS */}
      <div className="card card-full">
        <div className="section-header" style={{ justifyContent: 'space-between' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span className="section-icon"><Wrench size={16} /></span>
            <span>AI Maintenance Recommendations & Jev Decisions</span>
          </div>
          <span className={`badge ${jevDecisions?.jev_available ? 'badge-success' : 'badge-warning'}`}>
            {jevDecisions?.jev_available ? `Jev (${jevDecisions.engine})` : 'Deterministic Fallback (Jev Offline)'}
          </span>
        </div>

        {jevDecisions && (
          <>
            <div className="pm-jev-summary">
              <div>
                <span className="stat-label">Highest Priority</span>
                <span className="stat-value" style={{ textTransform: 'capitalize' }}>
                  {(jevDecisions.highest_priority || '—').replace(/_/g, ' ')}
                </span>
              </div>
              <div>
                <span className="stat-label">Inspect Component</span>
                <span className="stat-value" style={{ textTransform: 'capitalize' }}>
                  {(jevDecisions.immediate_inspection_component || 'none').replace(/_/g, ' ')}
                </span>
              </div>
              <div>
                <span className="stat-label">Maintenance Risk</span>
                <span className="stat-value" style={{ textTransform: 'capitalize' }}>
                  {jevDecisions.risk_level || '—'}
                  {jevDecisions.risk_score != null ? ` (${Number(jevDecisions.risk_score).toFixed(1)}/4)` : ''}
                </span>
              </div>
              <div>
                <span className="stat-label">Replace Battery Soon</span>
                <span className="stat-value">{jevDecisions.replace_battery_soon ? 'Yes' : 'No'}</span>
              </div>
              <div>
                <span className="stat-label">SSD Action</span>
                <span className="stat-value" style={{ textTransform: 'capitalize' }}>
                  {(jevDecisions.ssd_action || '—').replace(/_/g, ' ')}
                </span>
              </div>
              <div>
                <span className="stat-label">30-Day Service</span>
                <span className="stat-value">{jevDecisions.preventive_maintenance_30_days ? 'Recommended' : 'Not Required'}</span>
              </div>
              <div>
                <span className="stat-label">Continued Usage</span>
                <span className="stat-value">{jevDecisions.suitable_for_continued_usage ? 'Suitable' : 'Caution Advised'}</span>
              </div>
              <div>
                <span className="stat-label">Refurbish vs Replace</span>
                <span className="stat-value" style={{ textTransform: 'capitalize' }}>
                  {(jevDecisions.refurbish_vs_replace || '—').replace(/_/g, ' ')}
                </span>
              </div>
            </div>
            {!jevDecisions.jev_available && jevDecisions.status_note && (
              <div className="pm-note-box" style={{ marginTop: 10 }}>
                <strong>Jev Status:</strong> {jevDecisions.status_note} Set <code>TYPESAFE_API_KEY</code> in{' '}
                <code>diagnostic_agent/.env</code> to enable live TypeSafe Jev cloud inference; deterministic fallback is shown above.
              </div>
            )}
          </>
        )}

        {recommendations.length === 0 ? (
          <div className="empty-inline">No open maintenance recommendations.</div>
        ) : (
          <div className="timeline-list" style={{ marginTop: 12 }}>
            {recommendations.map((rec, idx) => (
              <div key={rec.id || idx} className="timeline-item">
                <div className="timeline-top">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <strong style={{ textTransform: 'uppercase' }}>{rec.component_type}</strong>
                    <span className={`badge ${priorityBadgeClass(rec.priority)}`}>{rec.priority} priority</span>
                    {rec.status && <span className="badge badge-muted">{rec.status}</span>}
                  </div>
                  {rec.id && rec.status === 'open' && (
                    <div style={{ display: 'flex', gap: 6 }}>
                      <button
                        type="button"
                        className="btn-secondary"
                        style={{ padding: '4px 10px', fontSize: 11 }}
                        onClick={() => handleUpdateRecStatus(rec.id, 'acknowledged')}
                      >
                        Acknowledge
                      </button>
                      <button
                        type="button"
                        className="btn-secondary"
                        style={{ padding: '4px 10px', fontSize: 11 }}
                        onClick={() => handleUpdateRecStatus(rec.id, 'resolved')}
                      >
                        Mark Resolved
                      </button>
                    </div>
                  )}
                </div>
                <p className="timeline-desc">{rec.description}</p>
                <div className="timeline-note">
                  <strong>Action:</strong> {rec.recommended_action}
                  {rec.timeframe ? ` · Timeframe: ${rec.timeframe}` : ''}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* F. AI DIAGNOSTIC REPORT & G. MODEL INTELLIGENCE STATUS */}
      <div className="dash-row">
        <div className="card" style={{ flex: 1.3 }}>
          <div className="section-header" style={{ justifyContent: 'space-between' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className="section-icon"><FileText size={16} /></span>
              <span>AI Diagnostic Report</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              {activeReport?.llm_engine && (
                <span className="badge badge-info">
                  {activeReport.llm_engine === 'local_template' ? 'Local Template Engine' : activeReport.llm_engine}
                </span>
              )}
              {reportHistory.length > 1 && (
                <select
                  className="device-select"
                  value={activeReport?.id || '0'}
                  onChange={(e) => {
                    const found = reportHistory.find((r, idx) => (r.id || String(idx)) === e.target.value);
                    if (found) setActiveReport(found);
                  }}
                >
                  {reportHistory.map((r, idx) => (
                    <option key={r.id || idx} value={r.id || String(idx)}>
                      {r.created_at ? new Date(r.created_at).toLocaleString() : `Report #${idx + 1}`}
                    </option>
                  ))}
                </select>
              )}
            </div>
          </div>

          {activeReport ? (
            <>
              <div className="pm-report-narrative">{activeReport.report_text}</div>
              {activeReport.report_sections && (
                <div className="pm-report-grid">
                  {Object.entries(activeReport.report_sections).map(([secKey, secVal]) => (
                    <div key={secKey} className="pm-report-sec">
                      <div className="pm-report-sec-title">{secKey.replace(/^\d+_/, '').replace(/_/g, ' ')}</div>
                      <div className="pm-report-sec-body">
                        {typeof secVal === 'string'
                          ? secVal
                          : JSON.stringify(secVal, null, 2)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </>
          ) : (
            <div className="empty-inline">
              No diagnostic report generated yet. Click "Run AI Predictive Analysis" to generate one.
            </div>
          )}
        </div>

        {/* G. MODEL INTELLIGENCE STATUS */}
        <div className="card" style={{ flex: 0.7 }}>
          <div className="section-header">
            <span className="section-icon"><Brain size={16} /></span>
            <span>Model Intelligence Status</span>
          </div>

          <div className="identity-rows">
            <div className="identity-row">
              <span>Active Mode</span>
              <span>{modelStatus?.mode_label || 'Mode A: Initial Estimation'}</span>
            </div>
            <div className="identity-row">
              <span>Model Name</span>
              <span>{modelStatus?.model_name || 'Heuristic Estimator'}</span>
            </div>
            <div className="identity-row">
              <span>Model Version</span>
              <span className="mono-val">{modelStatus?.model_version || '1.0.0-mode-a'}</span>
            </div>
            <div className="identity-row">
              <span>ML Predictions Enabled</span>
              <span>
                <span className={`badge ${modelStatus?.ml_ready ? 'badge-success' : 'badge-warning'}`}>
                  {modelStatus?.ml_ready ? 'Yes (Mode B)' : 'No (Mode A Fallback)'}
                </span>
              </span>
            </div>
            <div className="identity-row">
              <span>Training Data Available</span>
              <span>
                {modelStatus?.training_samples ?? 0} / {modelStatus?.min_required_samples ?? 50} scans (
                {modelStatus?.labelled_failures ?? 0}/{modelStatus?.min_required_failures ?? 10} labels)
              </span>
            </div>
            <div className="identity-row">
              <span>Last Training Date</span>
              <span>{modelStatus?.last_trained_at ? new Date(modelStatus.last_trained_at).toLocaleString() : 'Never trained'}</span>
            </div>
            <div className="identity-row">
              <span>Validation Performance</span>
              <span>
                {modelStatus?.ml_ready && modelStatus?.validation_metrics
                  ? JSON.stringify(modelStatus.validation_metrics)
                  : 'Not available (awaiting real labelled data)'}
              </span>
            </div>
            <div className="identity-row">
              <span>Jev Decision Engine</span>
              <span>{jevDecisions?.jev_available ? 'Available & Active' : 'Unavailable (Fallback Active)'}</span>
            </div>
            <div className="identity-row">
              <span>Cloud LLM Reports</span>
              <span>{llmConfigured ? 'Configured' : 'Unavailable (Local Template)'}</span>
            </div>
          </div>

          {modelStatus?.reasons && modelStatus.reasons.length > 0 && (
            <div className="pm-note-box" style={{ marginTop: 12 }}>
              {modelStatus.reasons.map((r, i) => (
                <div key={i}>• {r}</div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
