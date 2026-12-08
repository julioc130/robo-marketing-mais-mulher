"""Provision Evolution's database from the existing Render private network."""

import os
import re

import psycopg
from psycopg import sql


def provision():
    password = os.environ["EVOLUTION_PROVISION_DB_PASSWORD"]
    if not re.fullmatch(r"[0-9a-f]{64}", password):
        raise ValueError("Invalid provisioning secret format")

    role = "mm_evolution_app"
    database = "mm_evolution"
    with psycopg.connect(os.environ["DATABASE_URL"], sslmode="require", autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(61871020)")
        role_exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
        if not role_exists:
            conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role), sql.Literal(password)))
        database_owner = conn.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = %s", (database,)
        ).fetchone()
        if database_owner is None:
            # PostgreSQL 16+ gives role creators ADMIN without SET by default.
            if conn.info.server_version >= 160000:
                conn.execute(sql.SQL("GRANT {} TO CURRENT_USER WITH SET TRUE").format(sql.Identifier(role)))
            conn.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(database), sql.Identifier(role)))
        elif database_owner[0] != role:
            raise ValueError("Unexpected Evolution database owner")

    with psycopg.connect(os.environ["DATABASE_URL"], dbname=database, user=role,
                         password=password, sslmode="require") as conn:
        conn.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database)))
        conn.execute("SELECT 1")


if __name__ == "__main__":
    try:
        provision()
    except (ValueError, KeyError, psycopg.Error) as exc:
        status = getattr(exc, "sqlstate", None) or type(exc).__name__
        message = getattr(getattr(exc, "diag", None), "message_primary", "") or ""
        known_errors = ("permission denied to create role", "permission denied to create database", "must be able to SET ROLE")
        reason = next((item for item in known_errors if item in message), "check database privileges and credentials")
        print(f"Evolution database provisioning failed ({status}): {reason}")
        raise SystemExit(1) from None
    print("Evolution database and credentials verified")
