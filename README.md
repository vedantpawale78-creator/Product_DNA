# ProductDNA – Intelligent Digital Product Passport

ProductDNA follows a **manufacturer-first** Digital Product Passport workflow: manufacturers register devices with their original hardware baseline and claim verification code, buyers scan the device QR code or serial number to claim ownership, service centers submit repairs/upgrades verified against hardware scans, and anyone can inspect the public read-only QR passport without seeing private owner details.

---

## Project Structure

```
EDI/
├── diagnostic_agent/
│   ├── diagnostic_agent.py      Main agent + verification pipeline
│   ├── api_server.py            Local Flask API server (http://127.0.0.1:8787)
│   ├── hardware.py              Windows + psutil + TBS/TPM hardware collector
│   ├── collect_hardware.ps1     Unified Windows CIM/Registry collector script
│   ├── baseline.py              Deterministic Device ID & serial lookup
│   ├── comparison.py            Per-component verification & hardware diff engine
│   ├── tamper.py                Software tamper workflow & sensor abstraction
│   ├── trust_score.py           Explainable 0–100 Trust Score engine
│   ├── rul.py                   Device Health Score & RUL estimator
│   ├── ai_analysis.py           Local AI engine + optional Cloud LLM enrichment
│   ├── refresh_baseline.py      Authorized CLI re-baseline utility
│   └── tests/                   Pytest end-to-end test suite
├── supabase/
│   ├── schema.sql               Complete Manufacturer-First PostgreSQL + RLS + RPC schema
│   └── migrations/003_manufacturer_first.sql
└── web/                         React + TypeScript + Vite dashboard & QR passport
```

---

## Setup & Run on Windows

### 1. Supabase Setup

1. Create or open a project on [Supabase](https://supabase.com).
2. Open **SQL Editor** and execute `supabase/schema.sql`.
3. Create your first Admin account via Sign Up in the app, then promote it once in Supabase SQL Editor:
   ```sql
   UPDATE public.user_profiles SET role = 'admin', role_status = 'approved' WHERE email = 'your-admin@example.com';
   ```
   From then on, the Admin can approve Manufacturer / Service Center / Refurbisher / Recycler role requests in **Account & Roles**.
4. Copy `diagnostic_agent/.env.example` → `diagnostic_agent/.env` (`SUPABASE_URL` + **service_role** `SUPABASE_KEY`) and `web/.env.example` → `web/.env` (`VITE_SUPABASE_URL` + **anon** `VITE_SUPABASE_ANON_KEY`).

### 2. Python Agent & Local API Server

```powershell
cd diagnostic_agent
pip install -r requirements.txt
python api_server.py
```

### 3. React Frontend

```powershell
cd web
npm.cmd install
npm.cmd run dev -- --host 127.0.0.1 --port 5173
```

Open `http://127.0.0.1:5173/`.

### 4. Run Tests

```powershell
pytest diagnostic_agent/tests/test_productdna_workflow.py -v
```
