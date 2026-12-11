"""
config.py – Central configuration for the ProductDNA diagnostic agent.
All environment variables are read here. Never import credentials
directly from os.environ in other modules.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ──────────────────────────────────────────────────────────────
# Supabase
# ──────────────────────────────────────────────────────────────
SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY: str = os.getenv("SUPABASE_KEY", "")

if not SUPABASE_URL or not SUPABASE_KEY:
    raise EnvironmentError(
        "SUPABASE_URL and SUPABASE_KEY must be set in the .env file."
    )

# ──────────────────────────────────────────────────────────────
# Device & Optional Cloud AI
# ──────────────────────────────────────────────────────────────
DEVICE_NICKNAME: str = os.getenv("DEVICE_NICKNAME", "My Laptop")
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
JEV_API_KEY: str = os.getenv("JEV_API_KEY", "")
JEV_MODEL: str = os.getenv("JEV_MODEL", "")
NVIDIA_API_KEY: str = os.getenv("NVIDIA_API_KEY", "")
NEMOTRON_BASE_URL: str = os.getenv("NEMOTRON_BASE_URL", "") or "https://integrate.api.nvidia.com/v1"
NEMOTRON_TEXT_MODEL: str = os.getenv("NEMOTRON_TEXT_MODEL", "") or "nvidia/nemotron-3-super-120b-a12b"
NEMOTRON_VISION_MODEL: str = os.getenv("NEMOTRON_VISION_MODEL", "") or "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
NEMOTRON_THINKING: bool = os.getenv("NEMOTRON_THINKING", "").strip().lower() in ("1", "true", "yes", "on")
API_SERVER_HOST: str = os.getenv("API_SERVER_HOST", "127.0.0.1")
API_SERVER_PORT: int = int(os.getenv("API_SERVER_PORT", "8787"))

# ──────────────────────────────────────────────────────────────
# Weekly Digest Scheduler & Optional SMTP Email Notifications
# ──────────────────────────────────────────────────────────────
WEEKLY_DIGEST_ENABLED: bool = os.getenv("WEEKLY_DIGEST_ENABLED", "true").strip().lower() in ("1", "true", "yes", "on")
WEEKLY_DIGEST_INTERVAL_HOURS: float = float(os.getenv("WEEKLY_DIGEST_INTERVAL_HOURS", "168"))
WEEKLY_DIGEST_INITIAL_DELAY_SEC: float = float(os.getenv("WEEKLY_DIGEST_INITIAL_DELAY_SEC", "60"))
SMTP_HOST: str = os.getenv("SMTP_HOST", "")
SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER: str = os.getenv("SMTP_USER", "")
SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM: str = os.getenv("SMTP_FROM", "")

# ──────────────────────────────────────────────────────────────
# ESP-12E Physical Tamper Sensor (USB Serial)
# ──────────────────────────────────────────────────────────────
TAMPER_SENSOR_PORT: str = os.getenv("TAMPER_SENSOR_PORT", "auto")
TAMPER_SENSOR_BAUD: int = int(os.getenv("TAMPER_SENSOR_BAUD", "115200"))
TAMPER_SENSOR_AUTOSTART: bool = os.getenv("TAMPER_SENSOR_AUTOSTART", "true").strip().lower() in ("1", "true", "yes", "on")

# ──────────────────────────────────────────────────────────────
# Trust-score penalty weights (tweak without touching logic)
# ──────────────────────────────────────────────────────────────
PENALTY_CPU_CHANGE         = 25
PENALTY_MOTHERBOARD_CHANGE = 30
PENALTY_RAM_CHANGE         = 10
PENALTY_STORAGE_CHANGE     = 10
PENALTY_GPU_CHANGE         = 15
PENALTY_BIOS_CHANGE        = 20
PENALTY_BATTERY_DEGRADED   = 5    # per significant degradation flag
PENALTY_BATTERY_REPLACED   = 5
PENALTY_SECURITY_DISABLED  = 10
PENALTY_NETWORK_CHANGE     = 5
PENALTY_TAMPER_UNVERIFIED  = 10

# Battery health threshold below which degradation is flagged (%)
BATTERY_HEALTH_WARN_THRESHOLD = 70.0

# ──────────────────────────────────────────────────────────────
# RUL
# ──────────────────────────────────────────────────────────────
# Assumed total device lifespan in months (adjustable)
DEVICE_LIFESPAN_MONTHS = 84   # 7 years
