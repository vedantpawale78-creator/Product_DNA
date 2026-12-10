// src/components/QrCodeCard.tsx
import { useEffect, useState } from 'react';
import QRCode from 'qrcode';
import { QrCode, Copy, Check, Download, ExternalLink } from 'lucide-react';

interface Props {
  deviceId: string;
  onOpenPublicView?: () => void;
  compact?: boolean;
}

function getPassportUrl(deviceId: string): string {
  if (typeof window === 'undefined') return `?passport=${encodeURIComponent(deviceId)}`;
  const url = new URL(window.location.href);
  url.search = `?passport=${encodeURIComponent(deviceId)}`;
  url.hash = '';
  return url.toString();
}

export function QrCodeCard({ deviceId, onOpenPublicView, compact = false }: Props) {
  const [dataUrl, setDataUrl] = useState<string>('');
  const [copied, setCopied] = useState(false);

  const passportUrl = getPassportUrl(deviceId);

  useEffect(() => {
    let active = true;
    QRCode.toDataURL(passportUrl, {
      width: compact ? 148 : 200,
      margin: 2,
      color: { dark: '#0f172a', light: '#ffffff' },
    })
      .then((url) => {
        if (active) setDataUrl(url);
      })
      .catch(() => {
        if (active) setDataUrl('');
      });
    return () => {
      active = false;
    };
  }, [passportUrl, compact]);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(passportUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard API unavailable
    }
  };

  const handleDownload = () => {
    if (!dataUrl) return;
    const a = document.createElement('a');
    a.href = dataUrl;
    a.download = `ProductDNA-${deviceId}.png`;
    a.click();
  };

  return (
    <div className="qr-card">
      <div className="qr-image-wrap">
        {dataUrl ? (
          <img src={dataUrl} alt={`QR Code for ${deviceId}`} className="qr-image" />
        ) : (
          <div className="qr-placeholder">
            <QrCode size={48} />
          </div>
        )}
      </div>

      <div className="qr-meta">
        <div className="qr-caption">Public Read-Only Passport QR</div>
        <div className="qr-url" title={passportUrl}>
          {passportUrl}
        </div>
        <div className="qr-actions">
          <button type="button" className="btn-secondary" onClick={handleCopy}>
            {copied ? <Check size={13} /> : <Copy size={13} />}
            <span>{copied ? 'Copied' : 'Copy Link'}</span>
          </button>
          <button type="button" className="btn-secondary" onClick={handleDownload} disabled={!dataUrl}>
            <Download size={13} />
            <span>Save QR</span>
          </button>
          {onOpenPublicView && (
            <button type="button" className="btn-primary-sm" onClick={onOpenPublicView}>
              <ExternalLink size={13} />
              <span>Open Public View</span>
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
