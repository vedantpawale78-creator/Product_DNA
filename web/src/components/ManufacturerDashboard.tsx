// src/components/ManufacturerDashboard.tsx
import { useEffect, useState } from 'react';
import {
  Factory,
  Cpu,
  CheckCircle2,
  AlertCircle,
  QrCode,
  ExternalLink,
  AlertTriangle,
  Copy,
  Check,
  Stethoscope,
} from 'lucide-react';
import { supabase, AGENT_API_URL, verificationStatusMeta, getErrorMessage } from '../lib/supabase';
import type {
  Device,
  DeviceOwnerInfo,
  HardwareSnapshot,
  RegistrationRequest,
  Scan,
  TriageResult,
  UserProfile,
} from '../types';
import { QrCodeCard } from './QrCodeCard';

interface Props {
  profile: UserProfile;
  devices: Device[];
  ownersById?: Record<string, DeviceOwnerInfo>;
  requests: RegistrationRequest[];
  accessToken?: string | null;
  nemotronEnabled?: boolean;
  onRefresh: () => Promise<void>;
  onSelectDevice: (deviceId: string) => void;
  onOpenPublicPassport: (deviceId: string) => void;
}

export function ManufacturerDashboard({
  profile,
  devices,
  ownersById = {},
  requests,
  accessToken = null,
  nemotronEnabled = false,
  onRefresh,
  onSelectDevice,
  onOpenPublicPassport,
}: Props) {
  const [deviceSearch, setDeviceSearch] = useState('');
  const [ownershipFilter, setOwnershipFilter] = useState<'all' | 'claimed' | 'unclaimed'>('all');
  const [manufacturerName, setManufacturerName] = useState(profile.organization || '');
  const [brand, setBrand] = useState('');
  const [modelName, setModelName] = useState('');
  const [serialNumber, setSerialNumber] = useState('');
  const [deviceId, setDeviceId] = useState('');
  const [mfgDate, setMfgDate] = useState(new Date().toISOString().slice(0, 10));
  const [mfgLocation, setMfgLocation] = useState('');
  const [warrantyMonths, setWarrantyMonths] = useState(12);
  const [warrantyTerms, setWarrantyTerms] = useState('Standard OEM carry-in hardware warranty');

  // Hardware specs fields (can be typed OR autofilled from local agent /hardware)
  const [cpuModel, setCpuModel] = useState('');
  const [cpuCores, setCpuCores] = useState<number | ''>('');
  const [ramGb, setRamGb] = useState<number | ''>('');
  const [ramType, setRamType] = useState('DDR5');
  const [storageModel, setStorageModel] = useState('');
  const [storageGb, setStorageGb] = useState<number | ''>('');
  const [gpuName, setGpuName] = useState('');
  const [motherboardProduct, setMotherboardProduct] = useState('');
  const [biosVersion, setBiosVersion] = useState('');
  const [batteryDesignMwh, setBatteryDesignMwh] = useState<number | ''>('');
  const [osEdition, setOsEdition] = useState('');
  const [capturedSnapshot, setCapturedSnapshot] = useState<HardwareSnapshot | null>(null);

  const [autofilling, setAutofilling] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [createdResult, setCreatedResult] = useState<{ deviceId: string } | null>(null);
  const [feedback, setFeedback] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);
  const [flaggedScans, setFlaggedScans] = useState<Scan[]>([]);
  const [triageBusyId, setTriageBusyId] = useState<string | null>(null);
  const [triageByScan, setTriageByScan] = useState<Record<string, TriageResult>>({});
  const [copiedTicketScanId, setCopiedTicketScanId] = useState<string | null>(null);

  useEffect(() => {
    if (!nemotronEnabled || devices.length === 0) {
      return;
    }
    let active = true;
    const deviceIds = devices.map((d) => d.device_id);
    supabase
      .from('scans')
      .select('*')
      .in('device_id', deviceIds)
      .order('created_at', { ascending: false })
      .limit(30)
      .then(({ data }) => {
        if (!active) return;
        const rows = (data || []) as Scan[];
        setFlaggedScans(rows.filter((s) => Array.isArray(s.flags) && s.flags.length > 0));
      });
    return () => {
      active = false;
    };
  }, [nemotronEnabled, devices]);

  const visibleFlaggedScans = nemotronEnabled && devices.length > 0 ? flaggedScans : [];

  const handleTriageScan = async (scanId: string) => {
    setTriageBusyId(scanId);
    setFeedback(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/triage/${encodeURIComponent(scanId)}`, {
        method: 'POST',
        headers: {
          ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        },
        signal: AbortSignal.timeout(25000),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok || !data.triage) {
        throw new Error(data.error || 'Triage failed.');
      }
      setTriageByScan((prev) => ({ ...prev, [scanId]: data.triage as TriageResult }));
    } catch (err: unknown) {
      setFeedback({ type: 'err', text: getErrorMessage(err, 'Unable to triage flagged scan.') });
    } finally {
      setTriageBusyId(null);
    }
  };

  const handleCopyTicket = async (scanId: string, triage: TriageResult) => {
    const draft = triage.draft_ticket;
    const text = `[${draft.priority.toUpperCase()}] ${draft.title}\n\n${draft.description}`;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedTicketScanId(scanId);
      setTimeout(() => setCopiedTicketScanId(null), 2000);
    } catch {
      // Clipboard API unavailable
    }
  };

  const handleAutofillFromAgent = async () => {
    setAutofilling(true);
    setFeedback(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/hardware`, { signal: AbortSignal.timeout(30000) });
      const data = await res.json();
      if (!res.ok || !data.ok || !data.snapshot) {
        throw new Error(data.error || 'Local agent unavailable.');
      }
      const snap = data.snapshot as HardwareSnapshot;
      setCapturedSnapshot(snap);
      if (data.suggested_device_id) setDeviceId(data.suggested_device_id);
      if (data.detected_serial) setSerialNumber(data.detected_serial);

      const sysMfg = snap.motherboard?.system_manufacturer || snap.motherboard?.manufacturer || '';
      if (sysMfg) {
        setManufacturerName((prev) => prev || sysMfg);
        setBrand((prev) => prev || sysMfg);
      }
      if (snap.motherboard?.system_model) setModelName(snap.motherboard.system_model);
      if (snap.cpu?.model) setCpuModel(snap.cpu.model);
      if (snap.cpu?.physical_cores) setCpuCores(snap.cpu.physical_cores);
      const ramSum = snap.ram?.[0]?.summary;
      if (ramSum?.installed_gb) setRamGb(ramSum.installed_gb);
      if (snap.ram?.[0]?.modules?.[0]?.type) setRamType(snap.ram[0].modules[0].type);
      const drive = snap.disks?.[0]?.physical_drives?.[0];
      if (drive?.model) setStorageModel(drive.model);
      if (drive?.size_gb) setStorageGb(drive.size_gb);
      const primaryGpu = snap.gpus?.[0] || snap.gpu;
      if (primaryGpu?.name) setGpuName(primaryGpu.name);
      if (snap.motherboard?.product) setMotherboardProduct(snap.motherboard.product);
      if (snap.bios?.version) setBiosVersion(snap.bios.version);
      if (snap.battery?.design_capacity_mwh) setBatteryDesignMwh(snap.battery.design_capacity_mwh);
      if (snap.os?.edition) setOsEdition(snap.os.edition);

      setFeedback({ type: 'ok', text: 'Factory hardware profile captured from local machine.' });
    } catch (err: unknown) {
      setFeedback({
        type: 'err',
        text: err instanceof Error ? `${err.message} (Run python diagnostic_agent/api_server.py to autofill.)` : 'Autofill failed.',
      });
    } finally {
      setAutofilling(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setFeedback(null);

    const finalDeviceId =
      deviceId.trim() ||
      `PDNA-${serialNumber.trim().replace(/[^a-zA-Z0-9]/g, '').toUpperCase().slice(0, 12)}`;

    const hwProfile: HardwareSnapshot = capturedSnapshot
      ? { ...capturedSnapshot }
      : {
          os: { edition: osEdition.trim() || undefined, name: osEdition.trim() || 'OS' },
          cpu: {
            model: cpuModel.trim() || 'Unknown',
            physical_cores: cpuCores === '' ? null : Number(cpuCores),
          },
          ram: [
            {
              summary: { installed_gb: ramGb === '' ? null : Number(ramGb) },
              modules: ramGb !== '' ? [{ capacity_gb: Number(ramGb), type: ramType }] : [],
            },
          ],
          disks: [
            {
              physical_drives: storageModel.trim()
                ? [{ model: storageModel.trim(), size_gb: storageGb === '' ? null : Number(storageGb) }]
                : [],
            },
          ],
          gpus: gpuName.trim() ? [{ name: gpuName.trim(), type: 'discrete' }] : [],
          motherboard: {
            manufacturer: manufacturerName.trim(),
            product: motherboardProduct.trim() || modelName.trim(),
            serial: serialNumber.trim(),
            system_manufacturer: manufacturerName.trim(),
            system_model: modelName.trim(),
          },
          bios: {
            manufacturer: manufacturerName.trim(),
            version: biosVersion.trim() || 'Unknown',
            serial: serialNumber.trim(),
          },
          battery: batteryDesignMwh
            ? { available: true, design_capacity_mwh: Number(batteryDesignMwh), health_pct: 100 }
            : { available: false },
          security: {},
        };

    try {
      const { error } = await supabase.rpc('register_manufacturer_device', {
        p_device_id: finalDeviceId,
        p_nickname: `${brand.trim()} ${modelName.trim()}`.trim(),
        p_manufacturer_name: manufacturerName.trim(),
        p_brand: brand.trim(),
        p_model_name: modelName.trim(),
        p_serial_number: serialNumber.trim(),
        p_manufacturing_date: mfgDate || null,
        p_manufacturing_location: mfgLocation.trim(),
        p_warranty_months: Number(warrantyMonths) || 12,
        p_warranty_terms: warrantyTerms.trim(),
        p_original_hardware: hwProfile,
        p_claim_code: '',
      });
      if (error) throw error;

      setCreatedResult({ deviceId: finalDeviceId });
      setFeedback({ type: 'ok', text: `Device ${finalDeviceId} registered with original passport and QR code.` });
      await onRefresh();
    } catch (err: unknown) {
      setFeedback({
        type: 'err',
        text: getErrorMessage(err, 'Failed to register device.'),
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="dash">
      {feedback && (
        <div className={`alert-banner ${feedback.type === 'ok' ? 'alert-ok' : 'alert-err'}`}>
          {feedback.type === 'ok' ? <CheckCircle2 size={15} /> : <AlertCircle size={15} />}
          <span>{feedback.text}</span>
        </div>
      )}

      {/* Newly Created Device QR Card */}
      {createdResult && (
        <div className="card card-full">
          <div className="section-header">
            <span className="section-icon"><QrCode size={16} /></span>
            <span>Factory Passport Created: {createdResult.deviceId}</span>
          </div>
          <QrCodeCard
            deviceId={createdResult.deviceId}
            onOpenPublicView={() => onOpenPublicPassport(createdResult.deviceId)}
          />
        </div>
      )}

      {/* Register Factory Device Form */}
      <div className="card card-full">
        <div className="section-header">
          <span className="section-icon"><Factory size={16} /></span>
          <span>Manufacturer Device Registration</span>
          <div className="section-header-action">
            <button type="button" className="btn-secondary" onClick={handleAutofillFromAgent} disabled={autofilling}>
              <Cpu size={14} />
              <span>{autofilling ? 'Reading Hardware…' : 'Autofill From This PC'}</span>
            </button>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="form-stack">
          <div className="form-grid-3">
            <div className="form-field">
              <label>Manufacturer Name *</label>
              <input required value={manufacturerName} onChange={(e) => setManufacturerName(e.target.value)} placeholder="e.g., Lenovo" />
            </div>
            <div className="form-field">
              <label>Brand *</label>
              <input required value={brand} onChange={(e) => setBrand(e.target.value)} placeholder="e.g., Lenovo LOQ" />
            </div>
            <div className="form-field">
              <label>Device Model *</label>
              <input required value={modelName} onChange={(e) => setModelName(e.target.value)} placeholder="e.g., 15IRX9 (83DV)" />
            </div>
          </div>

          <div className="form-grid-2">
            <div className="form-field">
              <label>Serial Number *</label>
              <input required value={serialNumber} onChange={(e) => setSerialNumber(e.target.value)} placeholder="Unique factory serial" />
            </div>
            <div className="form-field">
              <label>ProductDNA Device ID</label>
              <input value={deviceId} onChange={(e) => setDeviceId(e.target.value)} placeholder="Auto-generated if blank" />
            </div>
          </div>

          <div className="form-grid-3">
            <div className="form-field">
              <label>Manufacturing Date</label>
              <input type="date" value={mfgDate} onChange={(e) => setMfgDate(e.target.value)} />
            </div>
            <div className="form-field">
              <label>Manufacturing Location</label>
              <input value={mfgLocation} onChange={(e) => setMfgLocation(e.target.value)} placeholder="e.g., Bengaluru, India" />
            </div>
            <div className="form-field">
              <label>Warranty (Months)</label>
              <input type="number" min={0} max={120} value={warrantyMonths} onChange={(e) => setWarrantyMonths(Number(e.target.value))} />
            </div>
          </div>

          <div className="form-field">
            <label>Warranty Terms</label>
            <input value={warrantyTerms} onChange={(e) => setWarrantyTerms(e.target.value)} />
          </div>

          <div className="sub-section-label" style={{ marginTop: 6 }}>Original Hardware Baseline Specifications</div>
          <div className="form-grid-3">
            <div className="form-field">
              <label>CPU Model</label>
              <input value={cpuModel} onChange={(e) => setCpuModel(e.target.value)} placeholder="e.g., Intel Core i5-13450HX" />
            </div>
            <div className="form-field">
              <label>CPU Cores</label>
              <input type="number" value={cpuCores} onChange={(e) => setCpuCores(e.target.value === '' ? '' : Number(e.target.value))} placeholder="10" />
            </div>
            <div className="form-field">
              <label>RAM (GB & Type)</label>
              <div style={{ display: 'flex', gap: 6 }}>
                <input type="number" value={ramGb} onChange={(e) => setRamGb(e.target.value === '' ? '' : Number(e.target.value))} placeholder="16" />
                <input value={ramType} onChange={(e) => setRamType(e.target.value)} placeholder="DDR5" />
              </div>
            </div>
          </div>

          <div className="form-grid-3">
            <div className="form-field">
              <label>Storage Model & Size (GB)</label>
              <div style={{ display: 'flex', gap: 6 }}>
                <input value={storageModel} onChange={(e) => setStorageModel(e.target.value)} placeholder="NVMe SSD" />
                <input type="number" value={storageGb} onChange={(e) => setStorageGb(e.target.value === '' ? '' : Number(e.target.value))} placeholder="512" />
              </div>
            </div>
            <div className="form-field">
              <label>Primary GPU</label>
              <input value={gpuName} onChange={(e) => setGpuName(e.target.value)} placeholder="e.g., NVIDIA RTX 4050" />
            </div>
            <div className="form-field">
              <label>Motherboard / BIOS Version</label>
              <div style={{ display: 'flex', gap: 6 }}>
                <input value={motherboardProduct} onChange={(e) => setMotherboardProduct(e.target.value)} placeholder="Board ID" />
                <input value={biosVersion} onChange={(e) => setBiosVersion(e.target.value)} placeholder="BIOS Ver" />
              </div>
            </div>
          </div>

          <div className="form-grid-2">
            <div className="form-field">
              <label>Design Battery Capacity (mWh)</label>
              <input type="number" value={batteryDesignMwh} onChange={(e) => setBatteryDesignMwh(e.target.value === '' ? '' : Number(e.target.value))} placeholder="60000" />
            </div>
            <div className="form-field">
              <label>Factory OS Edition</label>
              <input value={osEdition} onChange={(e) => setOsEdition(e.target.value)} placeholder="Windows 11 Home" />
            </div>
          </div>

          <button type="submit" className="btn-primary" style={{ width: 'fit-content' }} disabled={submitting}>
            <Factory size={14} />
            <span>{submitting ? 'Registering Device…' : 'Create Official Passport & QR'}</span>
          </button>
        </form>
      </div>

      {/* Registered Products List */}
      <div className="dash-row">
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><Factory size={16} /></span>
            <span>All Registered Devices ({devices.length})</span>
          </div>
          {devices.length === 0 ? (
            <p className="text-muted-sm">No devices registered yet.</p>
          ) : (
            (() => {
              const q = deviceSearch.trim().toLowerCase();
              const claimedCount = devices.filter((d) => Boolean(d.owner_id)).length;
              const unclaimedCount = devices.length - claimedCount;
              const filteredDevices = devices.filter((d) => {
                if (ownershipFilter === 'claimed' && !d.owner_id) return false;
                if (ownershipFilter === 'unclaimed' && d.owner_id) return false;
                if (!q) return true;
                const owner = d.owner_id ? ownersById[d.owner_id] : undefined;
                const haystack = [
                  d.device_id,
                  d.serial_number,
                  d.manufacturer_name,
                  d.brand,
                  d.model_name,
                  d.nickname,
                  owner?.full_name,
                  owner?.email,
                  owner?.phone,
                  owner?.locality,
                  owner?.user_code,
                ]
                  .filter(Boolean)
                  .join(' ')
                  .toLowerCase();
                return haystack.includes(q);
              });

              return (
                <div className="form-stack">
                  <div className="welcome-search-row" style={{ marginTop: 0 }}>
                    <input
                      type="text"
                      className="welcome-input"
                      placeholder="Filter by Device ID, Serial, Model, or Owner Name / Email / Locality…"
                      value={deviceSearch}
                      onChange={(e) => setDeviceSearch(e.target.value)}
                    />
                  </div>
                  <div className="auth-tabs" style={{ marginBottom: 4 }}>
                    <button
                      type="button"
                      className={`btn-secondary ${ownershipFilter === 'all' ? 'tab-active' : ''}`}
                      onClick={() => setOwnershipFilter('all')}
                    >
                      All ({devices.length})
                    </button>
                    <button
                      type="button"
                      className={`btn-secondary ${ownershipFilter === 'claimed' ? 'tab-active' : ''}`}
                      onClick={() => setOwnershipFilter('claimed')}
                    >
                      Claimed ({claimedCount})
                    </button>
                    <button
                      type="button"
                      className={`btn-secondary ${ownershipFilter === 'unclaimed' ? 'tab-active' : ''}`}
                      onClick={() => setOwnershipFilter('unclaimed')}
                    >
                      Unclaimed ({unclaimedCount})
                    </button>
                  </div>

                  {filteredDevices.length === 0 ? (
                    <p className="text-muted-sm">No devices match your filter.</p>
                  ) : (
                    <div className="timeline-list">
                      {filteredDevices.map((d) => {
                        const vMeta = verificationStatusMeta(d.verification_status);
                        const owner = d.owner_id ? ownersById[d.owner_id] : undefined;
                        return (
                          <div key={d.device_id} className="timeline-item">
                            <div className="timeline-top">
                              <strong>{d.brand || d.manufacturer_name} {d.model_name || d.nickname}</strong>
                              <div style={{ display: 'flex', gap: 6 }}>
                                <span className={`badge badge-${vMeta.badgeType}`}>{vMeta.label}</span>
                                <span className={`badge ${d.owner_id ? 'badge-info' : 'badge-muted'}`}>
                                  {d.owner_id ? 'Claimed' : 'Unclaimed'}
                                </span>
                              </div>
                            </div>
                            <div className="timeline-meta">
                              <span className="mono-val">{d.device_id}</span>
                              {d.serial_number && <span>· S/N: {d.serial_number}</span>}
                              {d.manufacturing_date && <span>· Mfg: {d.manufacturing_date}</span>}
                            </div>
                            {owner && (
                              <div className="timeline-meta" style={{ marginTop: 4 }}>
                                <span>
                                  Owner: <strong>{owner.full_name || owner.email}</strong>
                                  {owner.user_code ? ` (${owner.user_code})` : ''}
                                  {owner.email ? ` · ${owner.email}` : ''}
                                  {owner.phone ? ` · ${owner.phone}` : ''}
                                  {owner.locality ? ` · ${owner.locality}` : ''}
                                </span>
                              </div>
                            )}
                            <div className="form-actions" style={{ marginTop: 8 }}>
                              <button type="button" className="btn-secondary" onClick={() => onSelectDevice(d.device_id)}>
                                Inspect Dashboard
                              </button>
                              <button type="button" className="btn-secondary" onClick={() => onOpenPublicPassport(d.device_id)}>
                                <ExternalLink size={12} /> Public QR Passport
                              </button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })()
          )}
        </div>

        {/* Open Registration Requests */}
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><AlertCircle size={16} /></span>
            <span>Buyer Registration Requests ({requests.length})</span>
          </div>
          {requests.length === 0 ? (
            <p className="text-muted-sm">No pending registration requests.</p>
          ) : (
            <div className="timeline-list">
              {requests.map((r) => (
                <div key={r.id} className="timeline-item">
                  <div className="timeline-top">
                    <strong className="mono-val">S/N: {r.serial_number}</strong>
                    <span className="badge badge-warning">{r.status}</span>
                  </div>
                  <div className="timeline-meta">
                    <span>{r.brand || '—'} {r.model_name || ''}</span>
                    <span>· {new Date(r.created_at).toLocaleString()}</span>
                  </div>
                  {r.notes && <p className="timeline-desc">{r.notes}</p>}
                  {r.status === 'open' && (
                    <button
                      type="button"
                      className="btn-secondary"
                      style={{ marginTop: 8 }}
                      onClick={() => {
                        setSerialNumber(r.serial_number);
                        if (r.brand) setBrand(r.brand);
                        if (r.model_name) setModelName(r.model_name);
                      }}
                    >
                      Pre-fill Registration Form
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Feature 4: Flagged Scans Advisory Triage */}
      {nemotronEnabled && (
        <div className="card card-full">
          <div className="section-header">
            <span className="section-icon"><AlertTriangle size={16} /></span>
            <span>Flagged Scans — Advisory Triage ({visibleFlaggedScans.length})</span>
          </div>
          {visibleFlaggedScans.length === 0 ? (
            <p className="text-muted-sm">No flagged scans found across registered devices.</p>
          ) : (
            <div className="timeline-list">
              {visibleFlaggedScans.map((scan) => {
                const dev = devices.find((d) => d.device_id === scan.device_id);
                const triage = triageByScan[scan.id];
                const isBusy = triageBusyId === scan.id;
                return (
                  <div key={scan.id} className="timeline-item">
                    <div className="timeline-top">
                      <strong>
                        {dev ? `${dev.brand || ''} ${dev.model_name || dev.nickname}`.trim() : scan.device_id}
                      </strong>
                      <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                        <span className="badge badge-warning">{scan.flags.length} Flag(s)</span>
                        <button
                          type="button"
                          className="btn-secondary"
                          disabled={isBusy}
                          onClick={() => void handleTriageScan(scan.id)}
                        >
                          <Stethoscope size={13} />
                          <span>{isBusy ? 'Triaging…' : 'Triage'}</span>
                        </button>
                      </div>
                    </div>
                    <div className="timeline-meta">
                      <span>Scan: {scan.scan_type || 'verification'}</span>
                      <span>· {new Date(scan.created_at).toLocaleString()}</span>
                    </div>

                    {triage && (
                      <div className="triage-result-box">
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <strong style={{ fontSize: 13 }}>{triage.summary}</strong>
                          <span className="badge badge-info">Priority: {triage.draft_ticket.priority}</span>
                        </div>
                        {triage.likely_causes.length > 0 && (
                          <div>
                            <div className="sub-section-label">Likely Causes</div>
                            <ul className="recs-list">
                              {triage.likely_causes.map((c, idx) => (
                                <li key={idx} className="text-muted-sm">• {c}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                        {triage.next_inspection_steps.length > 0 && (
                          <div>
                            <div className="sub-section-label">Next Inspection Steps</div>
                            <ul className="recs-list">
                              {triage.next_inspection_steps.map((step, idx) => (
                                <li key={idx} className="text-muted-sm">• {step}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                        <div className="timeline-item" style={{ marginTop: 4 }}>
                          <div className="timeline-top">
                            <strong>Draft Ticket: {triage.draft_ticket.title}</strong>
                            <button
                              type="button"
                              className="btn-secondary"
                              onClick={() => void handleCopyTicket(scan.id, triage)}
                            >
                              {copiedTicketScanId === scan.id ? <Check size={12} /> : <Copy size={12} />}
                              <span>{copiedTicketScanId === scan.id ? 'Copied' : 'Copy Ticket Draft'}</span>
                            </button>
                          </div>
                          <p className="timeline-desc">{triage.draft_ticket.description}</p>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
