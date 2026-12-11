"""
manage_manufacturer.py – Backend-only CLI for provisioning and listing Manufacturer
(and authorized partner) accounts in Supabase.

Manufacturers cannot be created anywhere in the web UI; use this backend script
with SUPABASE_KEY (service_role) configured in diagnostic_agent/.env.
"""

from __future__ import annotations

import argparse
import sys
import uuid

from supabase_client import get_client


BACKEND_ROLES = ("manufacturer", "service_center", "refurbisher", "recycler")


def create_backend_account(
    email: str,
    password: str,
    name: str,
    organization: str,
    role: str = "manufacturer",
) -> dict:
    clean_email = email.strip().lower()
    if role not in BACKEND_ROLES:
        raise ValueError(f"Role must be one of {BACKEND_ROLES}")
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters.")

    client = get_client()
    prefix = "MFG" if role == "manufacturer" else role[:3].upper()
    user_code = f"{prefix}-{uuid.uuid4().hex[:8].upper()}"

    resp = client.auth.admin.create_user({
        "email": clean_email,
        "password": password,
        "email_confirm": True,
        "user_metadata": {
            "full_name": name.strip(),
            "organization": organization.strip(),
            "role": role,
            "user_code": user_code,
        },
    })
    user = getattr(resp, "user", None)
    if not user or not getattr(user, "id", None):
        raise RuntimeError("Supabase Auth did not return a created user.")

    base_row = {
        "id": user.id,
        "email": clean_email,
        "full_name": name.strip() or None,
        "role": role,
        "role_status": "approved",
        "organization": organization.strip() or None,
    }
    ext_row = {**base_row, "user_code": user_code}
    try:
        client.table("user_profiles").upsert(ext_row).execute()
    except Exception:
        client.table("user_profiles").upsert(base_row).execute()

    return {
        "id": user.id,
        "email": clean_email,
        "role": role,
        "organization": organization.strip(),
        "user_code": user_code,
    }


def list_backend_accounts(role: str | None = None) -> list[dict]:
    client = get_client()
    query = client.table("user_profiles").select("id,email,full_name,role,organization,created_at")
    if role:
        query = query.eq("role", role)
    else:
        query = query.in_("role", list(BACKEND_ROLES))
    return query.order("created_at", desc=True).execute().data or []


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage backend Manufacturer / Partner accounts.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_create = sub.add_parser("create", help="Manually create a Manufacturer (or Partner) account.")
    p_create.add_argument("--email", required=True, help="Account email address")
    p_create.add_argument("--password", required=True, help="Login password (min 6 chars)")
    p_create.add_argument("--name", default="", help="Full name or team name")
    p_create.add_argument("--organization", required=True, help="Manufacturer / company name")
    p_create.add_argument(
        "--role",
        default="manufacturer",
        choices=BACKEND_ROLES,
        help="Account role (default: manufacturer)",
    )

    p_list = sub.add_parser("list", help="List backend Manufacturer / Partner accounts.")
    p_list.add_argument("--role", choices=BACKEND_ROLES, default=None, help="Filter by role")

    args = parser.parse_args()
    try:
        if args.command == "create":
            res = create_backend_account(
                email=args.email,
                password=args.password,
                name=args.name,
                organization=args.organization,
                role=args.role,
            )
            print("Created backend account:")
            for k, v in res.items():
                print(f"  {k}: {v}")
        elif args.command == "list":
            rows = list_backend_accounts(role=args.role)
            if not rows:
                print("No matching backend accounts found.")
            for row in rows:
                print(
                    f"- {row.get('role')} | {row.get('email')} | "
                    f"org={row.get('organization') or '-'} | id={row.get('id')}"
                )
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
