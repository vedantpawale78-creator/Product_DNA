// src/components/LifecyclePanel.tsx
import { useRef, useState } from 'react';
import {
  History,
  Wrench,
  RefreshCw,
  ArrowRightLeft,
  Recycle,
  ShieldCheck,
  Clock,
  AlertCircle,
  CheckCircle2,
  KeyRound,
  MapPin,
  Upload,
} from 'lucide-react';
import {
  supabase,
  AGENT_API_URL,
  canSubmitServiceUpdate,
  canVerifyServiceUpdate,
  canTransferOwnership,
  canRecordRefurbishment,
  canRecordRecycling,
  canAuthorizeRebaseline,
  isScanVerifiableComponent,
  repairVerificationBadge,
  getErrorMessage,
} from '../lib/supabase';
import type {
  AgentLanguage,
  Device,
  LifecycleEvent,
  LifecycleEventType,
  OwnershipTransfer,
  ReceiptExtractionResponse,
  UserProfile,
} from '../types';

interface Props {
  device: Device;
  events: LifecycleEvent[];
  pendingTransfer: OwnershipTransfer | null;
  profile: UserProfile | null;
  accessToken: string | null;
  nemotronEnabled?: boolean;
  language?: AgentLanguage;
  onRefresh: () => Promise<void>;
}

const EVENT_LABELS: Record<LifecycleEventType, string> = {
  registration: 'Manufacturing & Registration',
  first_ownership_claim: 'First Ownership Claim',
  hardware_upgrade: 'Hardware Upgrade',
  repair: 'Repair',
  component_replacement: 'Component Replacement',
  ownership_transfer: 'Ownership Transfer',
  refurbishment: 'Refurbishment',
  recycling: 'Recycling',
  rebaseline: 'Authorized Baseline Update',
};

export function LifecyclePanel({
  device,
  events,
  pendingTransfer,
  profile,
  accessToken,
  nemotronEnabled: _nemotronEnabled = false,
  language = 'en',
  onRefresh,
}: Props) {
  const role = profile?.role ?? null;
  const isCurrentOwner = Boolean(profile && device.owner_id === profile.id);

  // Service / Repair Center / Refurbishment / Recycling form state
  const [eventType, setEventType] = useState<LifecycleEventType>('repair');
  const [centerName, setCenterName] = useState(profile?.organization || '');
  const [technicianName, setTechnicianName] = useState('');
  const [centerAddress, setCenterAddress] = useState('');
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [partChanged, setPartChanged] = useState<'yes' | 'no'>('yes');
  const [component, setComponent] = useState('ram');
  const [previousValue, setPreviousValue] = useState('');
  const [newValue, setNewValue] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [verifyingId, setVerifyingId] = useState<string | null>(null);
  const [rebaselining, setRebaselining] = useState(false);

  // Ownership Transfer state
  const [targetEmail, setTargetEmail] = useState('');
  const [transferNotes, setTransferNotes] = useState('');
  const [transferBusy, setTransferBusy] = useState(false);
  const [extractingDoc, setExtractingDoc] = useState(false);
  const [confirmingReceipt, setConfirmingReceipt] = useState(false);
  const [receiptDraft, setReceiptDraft] = useState<{
    receiptId: string;
    fileType: string;
    extractionSource: string;
    missingFields: string[];
    deviceMatch: ReceiptExtractionResponse['device_match'];
    candidateDevices: ReceiptExtractionResponse['candidate_devices'];
    selectedDeviceId: string;
    receiptType: string;
    eventType: LifecycleEventType;
    storeOrServiceCenter: string;
    serviceCenterAddress: string;
    serviceDate: string;
    brand: string;
    model: string;
    serialNumber: string;
    partChanged: boolean;
    component: string;
    replacementDetails: string;
    repairDescription: string;
    amountPaid: string;
    warrantyInfo: string;
    confidence: number;
  } | null>(null);
  const receiptInputRef = useRef<HTMLInputElement | null>(null);

  const [feedback, setFeedback] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  const handleReceiptUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;

    setExtractingDoc(true);
    setFeedback(null);
    try {
      const formData = new FormData();
      formData.append('file', file);
      formData.append('device_id', device.device_id);
      formData.append('lang', language);

      const res = await fetch(`${AGENT_API_URL}/agents/receipt/extract`, {
        method: 'POST',
        headers: {
          ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        },
        body: formData,
        signal: AbortSignal.timeout(35000),
      });
      const data = (await res.json().catch(() => ({}))) as Partial<ReceiptExtractionResponse> & { error?: string };
      if (!res.ok || !data.ok || !data.extracted) {
        throw new Error(data.error || 'Could not extract receipt information.');
      }

      const ext = data.extracted;
      const mappedEvent: LifecycleEventType = (
        ['first_ownership_claim', 'repair', 'hardware_upgrade', 'component_replacement', 'refurbishment', 'recycling'].includes(
          ext.lifecycle_event_type
        )
          ? ext.lifecycle_event_type
          : 'repair'
      ) as LifecycleEventType;

      const matchedId = data.device_match?.matched_device_id || device.device_id;
      setReceiptDraft({
        receiptId: data.receipt_id || '',
        fileType: data.file_type || 'file',
        extractionSource: data.extraction_source || 'local',
        missingFields: data.missing_fields || [],
        deviceMatch: data.device_match || {
          matched_device_id: matchedId,
          match_confidence: 'low',
          reason: 'Verify device selection.',
        },
        candidateDevices: data.candidate_devices || [],
        selectedDeviceId: matchedId,
        receiptType: ext.receipt_type || 'repair',
        eventType: mappedEvent,
        storeOrServiceCenter: ext.store_or_service_center || '',
        serviceCenterAddress: ext.service_center_address || '',
        serviceDate: ext.service_date || '',
        brand: ext.brand || '',
        model: ext.model || '',
        serialNumber: ext.serial_number || '',
        partChanged: Boolean(ext.part_changed),
        component: ext.component || 'ram',
        replacementDetails: ext.replacement_or_upgrade_details || '',
        repairDescription: ext.repair_description || '',
        amountPaid: ext.amount_paid || '',
        warrantyInfo: ext.warranty_info || '',
        confidence: Number(ext.confidence || 0),
      });

      setFeedback({
        type: 'ok',
        text: 'Receipt extracted! Review and edit the fields below, then click Confirm to save the lifecycle event.',
      });
    } catch (err: unknown) {
      setFeedback({
        type: 'err',
        text: getErrorMessage(err, 'Receipt extraction failed.'),
      });
    } finally {
      setExtractingDoc(false);
    }
  };

  const handleConfirmReceipt = async () => {
    if (!receiptDraft) return;

    setConfirmingReceipt(true);
    setFeedback(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/agents/receipt/confirm`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        },
        body: JSON.stringify({
          receipt_id: receiptDraft.receiptId,
          device_id: receiptDraft.selectedDeviceId,
          receipt_type: receiptDraft.receiptType,
          event_type: receiptDraft.eventType,
          store_or_service_center: receiptDraft.storeOrServiceCenter,
          service_center_address: receiptDraft.serviceCenterAddress,
          service_date: receiptDraft.serviceDate,
          part_changed: receiptDraft.partChanged,
          component: receiptDraft.partChanged ? receiptDraft.component : null,
          new_value: receiptDraft.replacementDetails,
          title: receiptDraft.replacementDetails || receiptDraft.repairDescription || `${receiptDraft.receiptType.replace(/_/g, ' ')}`,
          description: receiptDraft.repairDescription,
          amount_paid: receiptDraft.amountPaid,
          warranty_info: receiptDraft.warrantyInfo,
          run_verification: true,
          run_fresh_scan: false,
        }),
        signal: AbortSignal.timeout(30000),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok || !body.ok) {
        throw new Error(body.error || 'Could not confirm receipt event.');
      }

      setReceiptDraft(null);
      setFeedback({
        type: 'ok',
        text: body.verification?.notes
          ? `Lifecycle event saved from receipt: ${body.verification.notes}`
          : 'Lifecycle event confirmed and saved from receipt.',
      });
      await onRefresh();
    } catch (err: unknown) {
      setFeedback({
        type: 'err',
        text: getErrorMessage(err, 'Failed to confirm receipt event.'),
      });
    } finally {
      setConfirmingReceipt(false);
    }
  };

  const handleApplyReceiptToFormOnly = () => {
    if (!receiptDraft) return;
    setEventType(receiptDraft.eventType);
    if (receiptDraft.storeOrServiceCenter) setCenterName(receiptDraft.storeOrServiceCenter);
    if (receiptDraft.serviceCenterAddress) setCenterAddress(receiptDraft.serviceCenterAddress);
    setPartChanged(receiptDraft.partChanged ? 'yes' : 'no');
    if (receiptDraft.partChanged && receiptDraft.component) setComponent(receiptDraft.component);
    setTitle(receiptDraft.replacementDetails || receiptDraft.repairDescription || '');
    if (receiptDraft.replacementDetails) setNewValue(receiptDraft.replacementDetails);
    const notes = [
      receiptDraft.repairDescription,
      receiptDraft.serviceDate ? `Date: ${receiptDraft.serviceDate}` : '',
      receiptDraft.amountPaid ? `Amount: ${receiptDraft.amountPaid}` : '',
      receiptDraft.warrantyInfo ? `Warranty: ${receiptDraft.warrantyInfo}` : '',
    ]
      .filter(Boolean)
      .join(' · ');
    if (notes) setDescription(notes);
    setReceiptDraft(null);
    setFeedback({ type: 'ok', text: 'Manual lifecycle form pre-filled from receipt. Review and submit below.' });
  };

  const handleCancelReceipt = async () => {
    const id = receiptDraft?.receiptId;
    setReceiptDraft(null);
    if (id && accessToken) {
      await fetch(`${AGENT_API_URL}/agents/receipt/${encodeURIComponent(id)}/cancel`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${accessToken}` },
      }).catch(() => null);
    }
  };

  const isServiceAction = ['hardware_upgrade', 'repair', 'component_replacement'].includes(eventType);

  const allowedForSelectedType = (() => {
    if (!role) return false;
    if (isServiceAction) return canSubmitServiceUpdate(role, isCurrentOwner);
    if (eventType === 'refurbishment') return canRecordRefurbishment(role);
    if (eventType === 'recycling') return canRecordRecycling(role);
    return false;
  })();

  const normSpec = (val: string) =>
    val
      .trim()
      .toLowerCase()
      .replace(/(\d+)\.0+(\b|[a-z])/g, '$1$2')
      .replace(/\s+/g, '');

  const verifyEventWithScan = async (ev: LifecycleEvent) => {
    let resData: {
      ok?: boolean;
      matched?: boolean;
      verifiable?: boolean;
      validation_outcome?: string;
      verification_status?: string;
      notes?: string;
      error?: string;
    } | null = null;

    try {
      const res = await fetch(`${AGENT_API_URL}/verify-update`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        },
        body: JSON.stringify({ lifecycle_event_id: ev.id, run_fresh_scan: true }),
        signal: AbortSignal.timeout(35000),
      });
      resData = await res.json();
    } catch {
      const { data: latestScans } = await supabase
        .from('scans')
        .select('id, flags')
        .eq('device_id', device.device_id)
        .order('created_at', { ascending: false })
        .limit(1);

      const latest = latestScans?.[0];
      if (!latest) {
        throw new Error('Local agent offline (port 8787) and no scan found in database.');
      }

      const flags = (latest.flags || []) as Array<{ component?: string; current_value?: string; message?: string; type?: string }>;
      const hwFlags = flags.filter((f) => ['hardware_change', 'security_change'].includes(f.type || ''));
      const targetComp = (ev.component || '').trim().toLowerCase();
      const expected = (ev.new_value || '').trim();
      const didChangePart = ev.part_changed ?? Boolean(targetComp);

      let matched = false;
      let verifiable = true;
      let newStatus: 'verified' | 'rejected' | 'verification_pending' | 'not_applicable' = 'verification_pending';
      let outcome = 'not_detected';
      let notes = '';

      if (!didChangePart) {
        if (hwFlags.length === 0) {
          matched = true;
          newStatus = 'verified';
          outcome = 'validated';
          notes = 'Validated against latest scan: no hardware parts were changed compared to baseline.';
        } else {
          const changedList = Array.from(new Set(hwFlags.map((f) => (f.component || 'unknown').toUpperCase()))).join(', ');
          newStatus = 'rejected';
          outcome = 'mismatch';
          notes = `Scan mismatch: repair stated "No Part Changed", but scan recorded changes in ${changedList}.`;
        }
      } else if (!targetComp || !isScanVerifiableComponent(targetComp)) {
        verifiable = false;
        newStatus = 'not_applicable';
        outcome = 'not_verifiable';
        notes = `${targetComp ? targetComp.toUpperCase() : 'This physical part'} cannot be verified via software hardware scan. Saved with service center details.`;
      } else {
        const matches = flags.filter(
          (f) =>
            (f.component || '').trim().toLowerCase() === targetComp &&
            ['hardware_change', 'firmware_update', 'security_change'].includes(f.type || '')
        );
        if (matches.length > 0) {
          const expNorm = normSpec(expected);
          const specMatched =
            !expNorm ||
            matches.some(
              (m) =>
                normSpec(m.current_value || '').includes(expNorm) ||
                normSpec(m.message || '').includes(expNorm)
            );
          if (specMatched) {
            matched = true;
            newStatus = 'verified';
            outcome = 'validated';
            notes = `Confirmed ${targetComp.toUpperCase()} update in latest scan.`;
          } else {
            newStatus = 'rejected';
            outcome = 'mismatch';
            notes = `Scan mismatch: detected change in ${targetComp.toUpperCase()} did not match submitted spec "${ev.new_value}".`;
          }
        } else {
          newStatus = 'verification_pending';
          outcome = 'not_detected';
          notes = `No ${targetComp.toUpperCase()} change detected in latest scan. Remains Verification Pending.`;
        }
      }

      const { error: updErr } = await supabase
        .from('lifecycle_events')
        .update({
          verification_status: newStatus,
          verification_notes: notes,
          verified_scan_id: latest.id,
          ...(matched ? { verified_at: new Date().toISOString() } : {}),
        })
        .eq('id', ev.id);
      if (updErr) throw updErr;
      if (matched) {
        await supabase.from('device').update({ verification_status: 'verified' }).eq('device_id', device.device_id);
      }
      resData = { ok: true, matched, verifiable, validation_outcome: outcome, verification_status: newStatus, notes };
    }

    if (!resData?.ok) throw new Error(resData?.error || 'Quick scan validation failed.');
    return resData;
  };

  const handleSubmitEvent = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!profile || !allowedForSelectedType || !title.trim()) return;

    if (isServiceAction && (!centerName.trim() || !centerAddress.trim())) {
      setFeedback({
        type: 'err',
        text: 'Please enter both the Service/Repair Center Name and its full address.',
      });
      return;
    }

    setSubmitting(true);
    setFeedback(null);

    try {
      const didPartChange = isServiceAction && partChanged === 'yes';
      const scanVerifiable = isServiceAction && (!didPartChange || isScanVerifiableComponent(component));
      const initialStatus = isServiceAction
        ? scanVerifiable
          ? 'verification_pending'
          : 'not_applicable'
        : 'not_applicable';

      const { data: insertedRow, error } = await supabase
        .from('lifecycle_events')
        .insert({
          device_id: device.device_id,
          event_type: eventType,
          title: title.trim(),
          description: description.trim(),
          component: didPartChange ? component : null,
          previous_value: didPartChange ? previousValue.trim() || null : null,
          new_value: didPartChange ? newValue.trim() || null : null,
          performed_by: profile.id,
          actor_email: profile.email,
          actor_name: technicianName.trim() || profile.full_name || null,
          actor_role: profile.role,
          organization: centerName.trim() || profile.organization || null,
          service_center_address: centerAddress.trim() || null,
          part_changed: didPartChange,
          verification_status: initialStatus,
          metadata: {
            service_center_name: centerName.trim() || null,
            service_center_address: centerAddress.trim() || null,
            technician_name: technicianName.trim() || null,
            entered_via_owner_login: profile.role === 'owner',
            part_changed: didPartChange,
            scan_verifiable: scanVerifiable,
          },
        })
        .select('*')
        .single();
      if (error) throw error;

      if (eventType === 'refurbishment') {
        await supabase.from('device').update({ lifecycle_stage: 'refurbished' }).eq('device_id', device.device_id);
      } else if (eventType === 'recycling') {
        await supabase.from('device').update({ lifecycle_stage: 'recycled' }).eq('device_id', device.device_id);
      }

      setTitle('');
      setDescription('');
      setPreviousValue('');
      setNewValue('');

      if (isServiceAction && insertedRow) {
        try {
          const valRes = await verifyEventWithScan(insertedRow as LifecycleEvent);
          const isBad = valRes.validation_outcome === 'mismatch' || valRes.validation_outcome === 'not_detected';
          setFeedback({
            type: isBad ? 'err' : 'ok',
            text: valRes.notes || 'Repair record saved and checked via Quick Scan.',
          });
        } catch (scanErr: unknown) {
          if (scanVerifiable) {
            await supabase
              .from('device')
              .update({ verification_status: 'verification_pending' })
              .eq('device_id', device.device_id);
          }
          setFeedback({
            type: 'err',
            text: `Repair record saved, but Quick Scan could not run yet (${getErrorMessage(scanErr, 'local agent unreachable')}). Click "Quick Scan & Validate" on the record once the agent is running.`,
          });
        }
      } else {
        setFeedback({ type: 'ok', text: 'Lifecycle record saved.' });
      }
      await onRefresh();
    } catch (err: unknown) {
      setFeedback({ type: 'err', text: getErrorMessage(err, 'Failed to append lifecycle event.') });
    } finally {
      setSubmitting(false);
    }
  };

  const handleVerifyUpdate = async (ev: LifecycleEvent) => {
    setVerifyingId(ev.id);
    setFeedback(null);
    try {
      const resData = await verifyEventWithScan(ev);
      const isBad = resData.validation_outcome === 'mismatch' || resData.validation_outcome === 'not_detected';
      setFeedback({
        type: isBad ? 'err' : 'ok',
        text: resData.notes || 'Quick scan validation completed.',
      });
      await onRefresh();
    } catch (err: unknown) {
      setFeedback({ type: 'err', text: getErrorMessage(err, 'Unable to validate repair via quick scan.') });
    } finally {
      setVerifyingId(null);
    }
  };

  const handleInitiateTransfer = async (e: React.FormEvent) => {
    e.preventDefault();
    setTransferBusy(true);
    setFeedback(null);
    try {
      const { error } = await supabase.rpc('initiate_ownership_transfer', {
        p_device_id: device.device_id,
        p_to_email: targetEmail.trim(),
        p_notes: transferNotes.trim(),
      });
      if (error) throw error;
      setTargetEmail('');
      setTransferNotes('');
      setFeedback({
        type: 'ok',
        text: 'Ownership transfer initiated. The recipient buyer can now accept ownership transfer from their account.',
      });
      await onRefresh();
    } catch (err: unknown) {
      setFeedback({ type: 'err', text: getErrorMessage(err, 'Transfer initiation failed.') });
    } finally {
      setTransferBusy(false);
    }
  };

  const handleAcceptTransfer = async (e: React.FormEvent) => {
    e.preventDefault();
    setTransferBusy(true);
    setFeedback(null);
    try {
      const { error } = await supabase.rpc('accept_ownership_transfer', {
        p_device_id: device.device_id,
      });
      if (error) throw error;
      setFeedback({
        type: 'ok',
        text: 'Ownership transfer completed! Previous owner access has been revoked.',
      });
      await onRefresh();
    } catch (err: unknown) {
      setFeedback({ type: 'err', text: getErrorMessage(err, 'Could not accept transfer.') });
    } finally {
      setTransferBusy(false);
    }
  };

  const handleRebaseline = async () => {
    setRebaselining(true);
    setFeedback(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/rebaseline`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
        },
        body: JSON.stringify({
          device_id: device.device_id,
          reason: 'Authorized verification baseline update after verified service',
        }),
        signal: AbortSignal.timeout(35000),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        throw new Error(data.error || 'Authorized re-baseline failed.');
      }
      setFeedback({ type: 'ok', text: 'Verification baseline updated (original factory record preserved).' });
      await onRefresh();
    } catch (err: unknown) {
      setFeedback({ type: 'err', text: getErrorMessage(err, 'Re-baseline failed.') });
    } finally {
      setRebaselining(false);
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

      {/* Claim Unclaimed Device Card */}
      {profile && !device.owner_id && (
        <div className="card card-full">
          <div className="section-header">
            <span className="section-icon"><KeyRound size={16} /></span>
            <span>Claim Device Ownership</span>
            <span className="badge badge-info">Unclaimed</span>
          </div>
          <div className="welcome-search-row" style={{ alignItems: 'center', justifyContent: 'space-between' }}>
            <span className="text-muted-sm">
              This device is currently unclaimed. Link it to your account as the active owner.
            </span>
            <button
              type="button"
              className="btn-primary"
              disabled={transferBusy}
              onClick={async () => {
                setTransferBusy(true);
                setFeedback(null);
                try {
                  const { error } = await supabase.rpc('claim_device', {
                    p_device_id: device.device_id,
                  });
                  if (error) throw error;
                  setFeedback({ type: 'ok', text: 'Ownership claimed and linked to your account!' });
                  await onRefresh();
                } catch (err: unknown) {
                  setFeedback({ type: 'err', text: getErrorMessage(err, 'Could not claim device.') });
                } finally {
                  setTransferBusy(false);
                }
              }}
            >
              <KeyRound size={14} />
              <span>{transferBusy ? 'Claiming…' : 'Claim Ownership'}</span>
            </button>
          </div>
        </div>
      )}

      {/* Ownership Transfer Card */}
      {profile && (canTransferOwnership(role, isCurrentOwner) || (pendingTransfer && pendingTransfer.from_owner_id !== profile.id)) && (
        <div className="card card-full">
          <div className="section-header">
            <span className="section-icon"><ArrowRightLeft size={16} /></span>
            <span>Secure Ownership Transfer</span>
            {pendingTransfer && <span className="badge badge-warning">Transfer Pending</span>}
          </div>

          {canTransferOwnership(role, isCurrentOwner) && (
            <form onSubmit={handleInitiateTransfer} className="form-stack">
              <div className="form-grid-2">
                <div className="form-field">
                  <label>Recipient Buyer Email (Optional)</label>
                  <input
                    type="email"
                    placeholder="buyer@example.com"
                    value={targetEmail}
                    onChange={(e) => setTargetEmail(e.target.value)}
                  />
                </div>
                <div className="form-field">
                  <label>Transfer Notes</label>
                  <input
                    type="text"
                    placeholder="e.g., Sold with original charger"
                    value={transferNotes}
                    onChange={(e) => setTransferNotes(e.target.value)}
                  />
                </div>
              </div>
              <button type="submit" className="btn-primary" style={{ width: 'fit-content' }} disabled={transferBusy}>
                <ArrowRightLeft size={14} />
                <span>{transferBusy ? 'Initiating…' : 'Initiate Ownership Transfer'}</span>
              </button>
            </form>
          )}

          {pendingTransfer && pendingTransfer.from_owner_id !== profile.id && (
            <form onSubmit={handleAcceptTransfer} className="form-stack" style={{ marginTop: 12 }}>
              <p className="text-muted-sm">
                An ownership transfer is pending for this device. Click below to accept ownership and link this device to your account.
              </p>
              <div>
                <button type="submit" className="btn-primary" disabled={transferBusy}>
                  <KeyRound size={14} />
                  <span>{transferBusy ? 'Accepting…' : 'Accept Ownership Transfer'}</span>
                </button>
              </div>
            </form>
          )}
        </div>
      )}

      <div className="dash-row">
        {/* Service / Repair Center Details Form */}
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><Wrench size={16} /></span>
            <span>Service / Repair Center Log</span>
            <span className="badge badge-info">Quick Scan Validated</span>
          </div>

          {!profile ? (
            <div className="empty-inline">Sign in under Account & Roles to submit repair or service records.</div>
          ) : (
            <form onSubmit={handleSubmitEvent} className="form-stack">
              {isCurrentOwner && isServiceAction && (
                <p className="text-muted-sm">
                  Signed in as current owner — you or a service/repair center technician can enter repair details here
                  and immediately validate scan-verifiable hardware changes via Quick Scan.
                </p>
              )}

              {profile && (canSubmitServiceUpdate(role, isCurrentOwner) || canRecordRefurbishment(role) || canRecordRecycling(role)) && (
                <div className="claim-box" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
                    <span className="text-muted-sm">
                      <strong>AI Receipt-to-Event:</strong> Upload a purchase receipt, repair bill, or upgrade invoice (PDF, JPG, PNG, max 8 MB).
                    </span>
                    <input
                      ref={receiptInputRef}
                      type="file"
                      accept="application/pdf,image/png,image/jpeg,.pdf,.jpg,.jpeg,.png"
                      style={{ display: 'none' }}
                      onChange={handleReceiptUpload}
                    />
                    <button
                      type="button"
                      className="btn-secondary"
                      disabled={extractingDoc}
                      onClick={() => receiptInputRef.current?.click()}
                    >
                      <Upload size={13} />
                      <span>{extractingDoc ? 'Extracting Receipt…' : 'Upload Receipt (PDF / Image)'}</span>
                    </button>
                  </div>

                  {receiptDraft && (
                    <div className="triage-result-box" style={{ marginTop: 4 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <strong style={{ fontSize: 13 }}>Review Extracted Receipt Details (Confirmation Required)</strong>
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                          <span className="badge badge-info">
                            Confidence: {Math.round(receiptDraft.confidence * 100)}%
                          </span>
                          <span className="badge badge-muted">
                            {receiptDraft.fileType.toUpperCase()} · {receiptDraft.extractionSource}
                          </span>
                        </div>
                      </div>

                      {receiptDraft.missingFields.length > 0 && (
                        <div className="alert-banner alert-err" style={{ padding: '8px 12px', fontSize: 12 }}>
                          <AlertCircle size={14} />
                          <span>
                            Missing or uncertain fields: <strong>{receiptDraft.missingFields.join(', ')}</strong>. Please verify before confirming.
                          </span>
                        </div>
                      )}

                      <div className="text-muted-sm">
                        <strong>Device Match ({receiptDraft.deviceMatch.match_confidence}):</strong> {receiptDraft.deviceMatch.reason}
                      </div>

                      {receiptDraft.candidateDevices.length > 0 && (
                        <div className="form-field">
                          <label>Target Registered Device *</label>
                          <select
                            value={receiptDraft.selectedDeviceId}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, selectedDeviceId: e.target.value })}
                          >
                            {receiptDraft.candidateDevices.map((d) => (
                              <option key={d.device_id} value={d.device_id}>
                                {d.brand || ''} {d.model_name || d.nickname} ({d.device_id})
                                {d.serial_number ? ` · S/N ${d.serial_number}` : ''}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}

                      <div className="form-grid-3">
                        <div className="form-field">
                          <label>Receipt Type</label>
                          <select
                            value={receiptDraft.receiptType}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, receiptType: e.target.value })}
                          >
                            <option value="purchase">Purchase</option>
                            <option value="repair">Repair</option>
                            <option value="hardware_upgrade">Hardware Upgrade</option>
                            <option value="component_replacement">Component Replacement</option>
                            <option value="warranty_service">Warranty Service</option>
                          </select>
                        </div>
                        <div className="form-field">
                          <label>Lifecycle Event Type</label>
                          <select
                            value={receiptDraft.eventType}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, eventType: e.target.value as LifecycleEventType })}
                          >
                            <option value="repair">Repair</option>
                            <option value="hardware_upgrade">Hardware Upgrade</option>
                            <option value="component_replacement">Component Replacement</option>
                            <option value="first_ownership_claim">Purchase / Ownership Record</option>
                          </select>
                        </div>
                        <div className="form-field">
                          <label>Service / Purchase Date</label>
                          <input
                            type="date"
                            value={receiptDraft.serviceDate}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, serviceDate: e.target.value })}
                          />
                        </div>
                      </div>

                      <div className="form-grid-2">
                        <div className="form-field">
                          <label>Store / Service Center Name *</label>
                          <input
                            type="text"
                            value={receiptDraft.storeOrServiceCenter}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, storeOrServiceCenter: e.target.value })}
                            placeholder="Store or Authorized Center"
                          />
                        </div>
                        <div className="form-field">
                          <label>Center Address (Optional)</label>
                          <input
                            type="text"
                            value={receiptDraft.serviceCenterAddress}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, serviceCenterAddress: e.target.value })}
                            placeholder="Street / City"
                          />
                        </div>
                      </div>

                      <div className="form-grid-3">
                        <div className="form-field">
                          <label>Device Brand</label>
                          <input
                            type="text"
                            value={receiptDraft.brand}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, brand: e.target.value })}
                            placeholder="Brand"
                          />
                        </div>
                        <div className="form-field">
                          <label>Device Model</label>
                          <input
                            type="text"
                            value={receiptDraft.model}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, model: e.target.value })}
                            placeholder="Model"
                          />
                        </div>
                        <div className="form-field">
                          <label>Serial Number (if present)</label>
                          <input
                            type="text"
                            value={receiptDraft.serialNumber}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, serialNumber: e.target.value })}
                            placeholder="Serial number"
                          />
                        </div>
                      </div>

                      <div className="form-grid-3">
                        <div className="form-field">
                          <label>Part Changed?</label>
                          <select
                            value={receiptDraft.partChanged ? 'yes' : 'no'}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, partChanged: e.target.value === 'yes' })}
                          >
                            <option value="yes">Yes</option>
                            <option value="no">No</option>
                          </select>
                        </div>
                        <div className="form-field">
                          <label>Component</label>
                          <select
                            disabled={!receiptDraft.partChanged}
                            value={receiptDraft.component}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, component: e.target.value })}
                          >
                            <option value="ram">RAM</option>
                            <option value="storage">Storage</option>
                            <option value="battery">Battery</option>
                            <option value="gpu">GPU</option>
                            <option value="cpu">CPU</option>
                            <option value="motherboard">Motherboard</option>
                            <option value="bios">BIOS</option>
                            <option value="display">Display</option>
                            <option value="keyboard">Keyboard</option>
                            <option value="cooling">Cooling</option>
                            <option value="chassis">Chassis</option>
                          </select>
                        </div>
                        <div className="form-field">
                          <label>Amount Paid</label>
                          <input
                            type="text"
                            value={receiptDraft.amountPaid}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, amountPaid: e.target.value })}
                            placeholder="e.g., ₹4,500"
                          />
                        </div>
                      </div>

                      <div className="form-grid-2">
                        <div className="form-field">
                          <label>Replacement / Upgrade Details</label>
                          <input
                            type="text"
                            value={receiptDraft.replacementDetails}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, replacementDetails: e.target.value })}
                            placeholder="e.g., 32 GB DDR5 RAM"
                          />
                        </div>
                        <div className="form-field">
                          <label>Warranty Info</label>
                          <input
                            type="text"
                            value={receiptDraft.warrantyInfo}
                            onChange={(e) => setReceiptDraft({ ...receiptDraft, warrantyInfo: e.target.value })}
                            placeholder="e.g., 12 months warranty"
                          />
                        </div>
                      </div>

                      <div className="form-field">
                        <label>Repair / Invoice Description</label>
                        <input
                          type="text"
                          value={receiptDraft.repairDescription}
                          onChange={(e) => setReceiptDraft({ ...receiptDraft, repairDescription: e.target.value })}
                          placeholder="Summary of work or purchase"
                        />
                      </div>

                      <div className="form-actions">
                        <button
                          type="button"
                          className="btn-primary-sm"
                          disabled={confirmingReceipt}
                          onClick={() => void handleConfirmReceipt()}
                        >
                          <CheckCircle2 size={13} />
                          <span>{confirmingReceipt ? 'Saving Event…' : 'Confirm & Create Lifecycle Event'}</span>
                        </button>
                        <button type="button" className="btn-secondary" onClick={handleApplyReceiptToFormOnly}>
                          Pre-fill Manual Form
                        </button>
                        <button type="button" className="btn-secondary" onClick={() => void handleCancelReceipt()}>
                          Cancel
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}

              <div className="form-field">
                <label>Work / Lifecycle Event Type</label>
                <select value={eventType} onChange={(e) => setEventType(e.target.value as LifecycleEventType)}>
                  <option value="repair">Repair (Service / Repair Center)</option>
                  <option value="hardware_upgrade">Hardware Upgrade</option>
                  <option value="component_replacement">Component Replacement</option>
                  <option value="refurbishment">Refurbishment (Refurbisher / Service Center)</option>
                  <option value="recycling">Recycling (Recycler)</option>
                </select>
              </div>

              {!allowedForSelectedType && (
                <div className="role-warn-box">
                  {role === 'owner' && !isCurrentOwner && isServiceAction ? (
                    <span>
                      Only the <strong>current claimed owner</strong> (from their login) or an authorized{' '}
                      <strong>service center</strong> can insert repair details for this device.
                    </span>
                  ) : (
                    <span>
                      Your current role (<strong>{profile.role}</strong>) cannot submit{' '}
                      <strong>{EVENT_LABELS[eventType]}</strong> records.
                    </span>
                  )}
                </div>
              )}

              <div className="form-grid-2">
                <div className="form-field">
                  <label>Service / Repair Center Name {isServiceAction ? '*' : ''}</label>
                  <input
                    type="text"
                    required={isServiceAction}
                    placeholder="e.g., Lenovo Authorized Care Center"
                    value={centerName}
                    onChange={(e) => setCenterName(e.target.value)}
                    disabled={!allowedForSelectedType}
                  />
                </div>
                <div className="form-field">
                  <label>Technician / Entered By (Optional)</label>
                  <input
                    type="text"
                    placeholder="e.g., Technician Rahul S."
                    value={technicianName}
                    onChange={(e) => setTechnicianName(e.target.value)}
                    disabled={!allowedForSelectedType || !isServiceAction}
                  />
                </div>
              </div>

              <div className="form-field">
                <label>Part Changed?</label>
                <select
                  value={partChanged}
                  onChange={(e) => setPartChanged(e.target.value as 'yes' | 'no')}
                  disabled={!allowedForSelectedType || !isServiceAction}
                >
                  <option value="yes">Yes — Hardware Part Changed / Upgraded</option>
                  <option value="no">No — Repair Only (No Part Changed)</option>
                </select>
              </div>

              <div className="form-field">
                <label>Service / Repair Center Full Address {isServiceAction ? '*' : ''}</label>
                <textarea
                  rows={2}
                  required={isServiceAction}
                  placeholder="Full street address, area, city, state, PIN code (e.g., Shop 14, FC Road, Shivajinagar, Pune 411004)"
                  value={centerAddress}
                  onChange={(e) => setCenterAddress(e.target.value)}
                  disabled={!allowedForSelectedType}
                />
              </div>

              <div className="form-field">
                <label>What Repair / Work Was Done *</label>
                <input
                  type="text"
                  required
                  placeholder={
                    partChanged === 'yes' && isServiceAction
                      ? 'e.g., Replaced 512 GB NVMe SSD / Upgraded RAM to 32 GB'
                      : 'e.g., Cooling fan cleaned & thermal paste reapplied'
                  }
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  disabled={!allowedForSelectedType}
                />
              </div>

              {isServiceAction && partChanged === 'yes' && (
                <>
                  <div className="form-grid-3">
                    <div className="form-field">
                      <label>Changed Component</label>
                      <select value={component} onChange={(e) => setComponent(e.target.value)} disabled={!allowedForSelectedType}>
                        <optgroup label="Verifiable via Quick Scan">
                          <option value="ram">RAM / Memory</option>
                          <option value="storage">Storage (SSD / HDD)</option>
                          <option value="battery">Battery</option>
                          <option value="gpu">GPU / Graphics</option>
                          <option value="cpu">CPU / Processor</option>
                          <option value="motherboard">Motherboard</option>
                          <option value="bios">BIOS / Firmware</option>
                        </optgroup>
                        <optgroup label="Not Verifiable via OS Scan (Logged Only)">
                          <option value="display">Display / Screen Panel</option>
                          <option value="keyboard">Keyboard / Trackpad</option>
                          <option value="cooling">Cooling Fan / Thermal</option>
                          <option value="chassis">Chassis / Hinge / Port / Other</option>
                        </optgroup>
                      </select>
                    </div>
                    <div className="form-field">
                      <label>Previous Part / Spec</label>
                      <input value={previousValue} onChange={(e) => setPreviousValue(e.target.value)} placeholder="16 GB" disabled={!allowedForSelectedType} />
                    </div>
                    <div className="form-field">
                      <label>New Part / Spec</label>
                      <input value={newValue} onChange={(e) => setNewValue(e.target.value)} placeholder="32 GB" disabled={!allowedForSelectedType} />
                    </div>
                  </div>
                  <p className="text-muted-sm">
                    {isScanVerifiableComponent(component)
                      ? 'Scan-Verifiable: Quick Scan will inspect this PC and validate whether this change matches.'
                      : 'Not Scan-Verifiable: OS telemetry cannot read this physical part; Quick Scan will still confirm core hardware stayed intact.'}
                  </p>
                </>
              )}

              <div className="form-field">
                <label>Repair Notes / Work Order Details</label>
                <textarea
                  rows={2}
                  placeholder="Technician notes, invoice/job ID, or inspection summary..."
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  disabled={!allowedForSelectedType}
                />
              </div>

              <div className="form-actions">
                <button type="submit" className="btn-primary" disabled={!allowedForSelectedType || submitting}>
                  {eventType === 'recycling' ? <Recycle size={14} /> : <Wrench size={14} />}
                  <span>
                    {submitting
                      ? isServiceAction
                        ? 'Saving & Running Quick Scan…'
                        : 'Saving…'
                      : isServiceAction
                        ? 'Save & Quick Scan Verify'
                        : 'Save Lifecycle Record'}
                  </span>
                </button>

                {canAuthorizeRebaseline(role) && (
                  <button type="button" className="btn-secondary" onClick={handleRebaseline} disabled={rebaselining}>
                    <RefreshCw size={14} className={rebaselining ? 'spin' : ''} />
                    <span>{rebaselining ? 'Updating…' : 'Authorized Re-baseline'}</span>
                  </button>
                )}
              </div>
            </form>
          )}
        </div>

        {/* Immutable Lifecycle Timeline */}
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><History size={16} /></span>
            <span>Immutable Lifecycle & Repair History ({events.length})</span>
          </div>

          {events.length === 0 ? (
            <div className="placeholder-center">No lifecycle records yet.</div>
          ) : (
            <div className="timeline-list">
              {events.map((ev) => {
                const isPending = ev.verification_status === 'verification_pending';
                const isRejected = ev.verification_status === 'rejected';
                const isVerified = ev.verification_status === 'verified';
                const isService = ['hardware_upgrade', 'repair', 'component_replacement'].includes(ev.event_type);
                const centerAddr =
                  ev.service_center_address ||
                  (ev.metadata?.service_center_address as string | undefined) ||
                  null;
                const techName =
                  (ev.metadata?.technician_name as string | undefined) ||
                  null;
                const didChangePart =
                  ev.part_changed ??
                  (ev.metadata?.part_changed as boolean | undefined) ??
                  Boolean(ev.component);
                const statusMeta = repairVerificationBadge(ev.verification_status);

                return (
                  <div key={ev.id} className="timeline-item">
                    <div className="timeline-top">
                      <strong>{ev.title}</strong>
                      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                        {isService && (
                          <span className={`badge ${didChangePart ? 'badge-info' : 'badge-muted'}`}>
                            {didChangePart ? 'Part Changed: Yes' : 'Part Changed: No'}
                          </span>
                        )}
                        <span className={`badge ${isService ? statusMeta.badgeClass : isVerified ? 'badge-success' : isPending ? 'badge-warning' : isRejected ? 'badge-danger' : 'badge-muted'}`}>
                          {isVerified && <ShieldCheck size={10} style={{ marginRight: 4 }} />}
                          {isPending && <Clock size={10} style={{ marginRight: 4 }} />}
                          {isRejected && <AlertCircle size={10} style={{ marginRight: 4 }} />}
                          {isService ? statusMeta.label : ev.verification_status.replace(/_/g, ' ')}
                        </span>
                      </div>
                    </div>

                    <div className="timeline-meta">
                      <span>{EVENT_LABELS[ev.event_type] || ev.event_type}</span>
                      {ev.component && <span>· {ev.component.toUpperCase()}</span>}
                      {ev.organization && <span>· Center: {ev.organization}</span>}
                      {techName && <span>· Tech: {techName}</span>}
                      {ev.actor_role && <span>({ev.actor_role})</span>}
                      <span>· {new Date(ev.created_at).toLocaleString()}</span>
                    </div>

                    {centerAddr && (
                      <div className="timeline-meta" style={{ textTransform: 'none', color: 'var(--text)' }}>
                        <MapPin size={12} style={{ color: 'var(--accent)', flexShrink: 0 }} />
                        <span>Address: {centerAddr}</span>
                      </div>
                    )}

                    {(ev.previous_value || ev.new_value) && (
                      <div className="timeline-diff">
                        {ev.previous_value && <span className="flag-diff-base">{ev.previous_value}</span>}
                        {ev.previous_value && ev.new_value && <span>→</span>}
                        {ev.new_value && <span className="highlight-val">{ev.new_value}</span>}
                      </div>
                    )}

                    {ev.description && <p className="timeline-desc">{ev.description}</p>}
                    {ev.verification_notes && <p className="timeline-note">{ev.verification_notes}</p>}

                    {isService && (isPending || isRejected) && canVerifyServiceUpdate(role, isCurrentOwner) && (
                      <div style={{ marginTop: 8 }}>
                        <button
                          type="button"
                          className="btn-secondary"
                          onClick={() => handleVerifyUpdate(ev)}
                          disabled={verifyingId === ev.id}
                        >
                          <ShieldCheck size={13} />
                          <span>{verifyingId === ev.id ? 'Running Quick Scan…' : 'Quick Scan & Validate'}</span>
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
