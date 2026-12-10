// src/components/EmptyState.tsx
import { Terminal } from 'lucide-react';

interface EmptyStateProps {
  type: 'no-device' | 'no-scans';
}

export function EmptyState({ type }: EmptyStateProps) {
  return (
    <div className="empty-state">
      <div className="empty-icon">
        <Terminal size={40} />
      </div>
      {type === 'no-device' ? (
        <>
          <h2 className="empty-title">No ProductDNA Passport Exists Yet</h2>
          <p className="empty-desc">
            Run the diagnostic agent to register this laptop and create its digital identity.
          </p>
          <div className="code-block">
            <code>cd diagnostic_agent</code>
            <code>python diagnostic_agent.py</code>
          </div>
        </>
      ) : (
        <>
          <h2 className="empty-title">Device Registered</h2>
          <p className="empty-desc">
            No verification scans yet. Run the agent again to perform the first scan.
          </p>
          <div className="code-block">
            <code>cd diagnostic_agent</code>
            <code>python diagnostic_agent.py</code>
          </div>
        </>
      )}
    </div>
  );
}
