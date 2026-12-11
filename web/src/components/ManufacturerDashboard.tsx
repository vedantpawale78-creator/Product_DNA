// src/components/ManufacturerDashboard.tsx
import { useState } from 'react';
import {
  Factory,
  Cpu,
  CheckCircle2,
  AlertCircle,
  QrCode,
  ExternalLink,
} from 'lucide-react';
import { supabase, AGENT_API_URL, getErrorMessage } from '../lib/supabase';
import type {
  Device,
  HardwareSnapshot,
  UserProfile,
} from '../types';
import { QrCodeCard } from './QrCodeCard';

interface Props {
  profile: UserProfile;
  devices: Device[];
  onRefresh: () => Promise<void>;
  onOpenPublicPassport: (deviceId: string) => void;
}

export function ManufacturerDashboard({
  profile,
  devices,
  onRefresh,
  onOpenPublicPassport,
}: Props) {
  const [deviceSearch, setDeviceSearch] = useState('');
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

      {/* Registered Devices List (Names & Public Passports Only) */}
      <div className="card card-full">
        <div className="section-header">
          <span className="section-icon"><Factory size={16} /></span>
          <span>Registered Devices ({devices.length})</span>
        </div>
        {devices.length === 0 ? (
          <p className="text-muted-sm">No devices registered yet.</p>
        ) : (
          (() => {
            const q = deviceSearch.trim().toLowerCase();
            const filteredDevices = devices.filter((d) => {
              if (!q) return true;
              const displayName = [d.brand, d.model_name, d.nickname, d.manufacturer_name]
                .filter(Boolean)
                .join(' ')
                .toLowerCase();
              return displayName.includes(q);
            });

            return (
              <div className="form-stack">
                <div className="welcome-search-row" style={{ marginTop: 0 }}>
                  <input
                    type="text"
                    className="welcome-input"
                    placeholder="Filter by registered device name…"
                    value={deviceSearch}
                    onChange={(e) => setDeviceSearch(e.target.value)}
                  />
                </div>

                {filteredDevices.length === 0 ? (
                  <p className="text-muted-sm">No devices match your filter.</p>
                ) : (
                  <div className="timeline-list">
                    {filteredDevices.map((d) => {
                      const deviceName =
                        [d.brand || d.manufacturer_name, d.model_name || d.nickname]
                          .filter(Boolean)
                          .join(' ')
                          .trim() || 'Registered Device';
                      return (
                        <div key={d.device_id} className="timeline-item">
                          <div className="timeline-top" style={{ alignItems: 'center' }}>
                            <strong>{deviceName}</strong>
                            <button
                              type="button"
                              className="btn-secondary"
                              onClick={() => onOpenPublicPassport(d.device_id)}
                            >
                              <ExternalLink size={12} /> Public Passport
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
    </div>
  );
}
