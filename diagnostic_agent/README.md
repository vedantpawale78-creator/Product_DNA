# ProductDNA – Diagnostic Agent

## Setup

```powershell
cd diagnostic_agent
pip install -r requirements.txt
copy .env.example .env
```

Edit `.env`:

```env
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_KEY=your-service-role-key
DEVICE_NICKNAME=My Laptop
GEMINI_API_KEY=
OPENAI_API_KEY=
API_SERVER_HOST=127.0.0.1
API_SERVER_PORT=8787
```

> Use the **service_role** key in `diagnostic_agent/.env` (never in `web/.env`).

## Commands

| Command | Action |
|---|---|
| `python diagnostic_agent.py` | Normal scan (establishes baseline on first run) |
| `python diagnostic_agent.py --tamper` | Simulate software tamper workflow |
| `python api_server.py` | Start local HTTP API (`http://127.0.0.1:8787`) |
| `python refresh_baseline.py` | Authorized manual baseline refresh |
| `pytest tests/test_productdna_workflow.py -v` | Run automated workflow test suite |
