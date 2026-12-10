// src/components/Header.tsx
import { Shield } from 'lucide-react';

export function Header() {
  return (
    <header className="header">
      <div className="header-inner">
        <div className="header-brand">
          <div className="header-icon">
            <Shield size={22} />
          </div>
          <div>
            <h1 className="header-title">ProductDNA</h1>
            <p className="header-sub">Intelligent Digital Product Passport</p>
          </div>
        </div>
      </div>
    </header>
  );
}
