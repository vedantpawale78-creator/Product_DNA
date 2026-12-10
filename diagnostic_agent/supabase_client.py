"""
supabase_client.py – Thin wrapper around the Supabase Python client.

Provides a single shared client instance used by all other agent modules.
"""

from supabase import create_client, Client
from config import SUPABASE_URL, SUPABASE_KEY

_client: Client | None = None


def get_client() -> Client:
    """Return (or create) the shared Supabase client."""
    global _client
    if _client is None:
        _client = create_client(SUPABASE_URL, SUPABASE_KEY)
    return _client
