import os
import json
import psycopg2
from typing import Optional


def _get_pg_credentials():
    vcap = os.environ.get("VCAP_SERVICES")
    if vcap:
        # Deployed on BTP — parse VCAP_SERVICES
        services = json.loads(vcap)
        creds = services["postgresql-db"][0]["credentials"]
        return {
            "host":     creds["hostname"],
            "port":     int(creds["port"]),
            "dbname":   creds["dbname"],
            "user":     creds["username"],
            "password": creds["password"],
            "sslmode":  creds.get("sslmode", "verify-full")
        }
    else:
        # Local dev — use env vars from .env file
        return {
            "host":     os.environ.get("PG_HOST", "localhost"),
            "port":     int(os.environ.get("PG_PORT", 5432)),
            "dbname":   os.environ.get("PG_DATABASE", ""),
            "user":     os.environ.get("PG_USER", ""),
            "password": os.environ.get("PG_PASSWORD",""),
            "sslmode":  os.environ.get("PG_SSLMODE", "disable")
        }

def _get_connection():
    conn = psycopg2.connect(**_get_pg_credentials())
    with conn.cursor() as cur:
        cur.execute("SET search_path TO po_schema, public;")
        
    return conn

def check_correction(po_shorttext: str) -> Optional[str]:
    """
    Exact-match lookup against po_schema.gl_corrections.
    Returns the corrected GL code if this exact shorttext was previously
    corrected by a human, else None (fall through to LLM + matcher).
    """

    if not po_shorttext or not po_shorttext.strip():
        return None

    conn = None
    try:
        conn = _get_connection()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT gl_code FROM gl_corrections WHERE po_shorttext = %s;",
                (po_shorttext.strip(),)
            )
            row = cur.fetchone()

        if row:
            print(f"[Corrections] HIT: '{po_shorttext}' → GL {row[0]}")
            return row[0]

        print(f"[Corrections] MISS: '{po_shorttext}'")
        return None
    except Exception as e:
        print(f"[Corrections] Lookup error (non-fatal): {e}")
        return None
    finally:
        if conn:
            conn.close()


def save_correction(po_shorttext: str, corrected_gl: str) -> bool:
    """
    Upserts a human correction. ON CONFLICT ensures the latest human
    decision always overwrites an older one for the same short text.
    """
    if not po_shorttext.strip() or not corrected_gl.strip():
        return False

    conn = None
    try:
        conn = _get_connection()
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO gl_corrections (po_shorttext, gl_code)
                VALUES (%s, %s)
                ON CONFLICT (po_shorttext)
                DO UPDATE SET
                    gl_code      = EXCLUDED.gl_code,
                    corrected_at = NOW();
            """, (po_shorttext.strip(), corrected_gl.strip()))
        conn.commit()
        print(f"[Corrections] Saved: '{po_shorttext}' → {corrected_gl}")
        return True

    except Exception as e:
        print(f"[Corrections] Save error: {e}")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()
