"""PostgreSQL (Neon) access layer — Neon HTTPS SQL API.

Neon exposes a serverless HTTP endpoint that accepts SQL over HTTPS:
    POST https://<host>/sql
    Neon-Connection-String: <full connection string>
    body: {"query": "...", "params": [...]}

This avoids any TCP port dependency (5432 or 443) and works on every
host that has outbound HTTPS.
"""
import json
import logging
import re
import urllib.request
from datetime import date, datetime
from decimal import Decimal

from flask import g, current_app

log = logging.getLogger(__name__)


# ── Neon HTTPS helpers ───────────────────────────────────────────────────────

def _api_url(host):
    """Build the Neon HTTPS SQL endpoint from the connection hostname.

    Neon pooler hosts look like:
      ep-divine-math-bd5clajj-pooler.c-8.us-east-2.aws.neon.tech
    The HTTP SQL API lives at:
      https://ep-divine-math-bd5clajj-pooler.c-8.us-east-2.aws.neon.tech/sql
    (same host, just /sql path — NOT api.*)
    """
    return f'https://{host}/sql'


def _clean_conn_string(url):
    """Strip query params that the HTTP endpoint doesn't understand."""
    return re.sub(r'[?&]channel_binding=[^&]*', '', url).rstrip('?').rstrip('&')


def _convert_params(params):
    """Serialise Python values to JSON-safe types Neon's HTTP API understands."""
    out = []
    for p in params:
        if p is None:
            out.append(None)
        elif isinstance(p, bool):
            out.append(p)
        elif isinstance(p, int):
            out.append(p)          # keep as JSON number
        elif isinstance(p, float):
            out.append(p)          # keep as JSON number
        elif isinstance(p, datetime):
            out.append(p.strftime('%Y-%m-%d %H:%M:%S'))
        elif isinstance(p, date):
            out.append(p.strftime('%Y-%m-%d'))
        elif isinstance(p, Decimal):
            out.append(float(p))
        else:
            # Attempt to coerce numeric strings to numbers so PostgreSQL
            # integer columns match correctly over the HTTP API.
            try:
                out.append(int(p))
            except (ValueError, TypeError):
                try:
                    out.append(float(p))
                except (ValueError, TypeError):
                    out.append(p)
    return out


def _to_dollar(sql):
    """%s placeholders -> $1, $2, … (Neon HTTP uses $N notation)."""
    result = []
    n = 0
    i = 0
    while i < len(sql):
        c = sql[i]
        # Skip over single-quoted string literals unchanged
        if c == "'":
            result.append(c)
            i += 1
            while i < len(sql):
                c = sql[i]
                result.append(c)
                i += 1
                if c == "'":
                    # escaped quote ''
                    if i < len(sql) and sql[i] == "'":
                        result.append(sql[i])
                        i += 1
                    else:
                        break
        elif c == '%' and i + 1 < len(sql) and sql[i + 1] == 's':
            n += 1
            result.append(f'${n}')
            i += 2
        else:
            result.append(c)
            i += 1
    return ''.join(result)


def _http_query(sql, params=()):
    """Execute one SQL statement via Neon's HTTPS endpoint, return raw data."""
    cfg = current_app.config['DB']
    if not cfg.get('HOST'):
        raise RuntimeError(
            'DATABASE_URL is not set. Add it as an environment variable.')

    conn_str = _clean_conn_string(current_app.config['DB_URL'])
    dollar_sql = _to_dollar(sql)
    payload = json.dumps({
        'query': dollar_sql,
        'params': _convert_params(list(params)),
    }).encode('utf-8')

    req = urllib.request.Request(
        _api_url(cfg['HOST']),
        data=payload,
        method='POST',
        headers={
            'Content-Type': 'application/json',
            'Neon-Connection-String': conn_str,
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode('utf-8')
    except urllib.error.HTTPError as e:
        detail = e.read().decode('utf-8')[:800]
        log.error('Neon HTTP %s for SQL: %s | detail: %s', e.code, dollar_sql[:200], detail)
        raise RuntimeError(f'Database HTTP error {e.code}: {detail}') from e
    except Exception as e:
        log.error('Neon connection error: %s', e)
        raise RuntimeError(f'Cannot reach the Neon HTTPS endpoint: {e}') from e

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        log.error('Neon non-JSON response: %s', raw[:400])
        raise RuntimeError(f'Unexpected response from Neon: {raw[:200]}') from e

    # Neon returns {"message": "..."} on error
    if isinstance(data, dict) and 'message' in data and 'fields' not in data:
        log.error('Neon query error: %s | sql: %s', data['message'], dollar_sql[:200])
        raise RuntimeError(f"Database error: {data['message']}")

    return data


# ── Public API ───────────────────────────────────────────────────────────────

# PostgreSQL type OIDs returned in Neon's "fields[].dataTypeID"
_DATE_OIDS      = {1082}            # date
_TIMESTAMP_OIDS = {1114, 1184}      # timestamp, timestamptz
_INT_OIDS       = {20, 21, 23, 26}  # int8, int2, int4, oid
_FLOAT_OIDS     = {700, 701}        # float4, float8
_NUMERIC_OIDS   = {1700}            # numeric


def _cast_value(value, oid):
    """Convert a string value from the Neon HTTP API to the right Python type."""
    if value is None:
        return None
    if oid in _TIMESTAMP_OIDS:
        for fmt in ('%Y-%m-%dT%H:%M:%S.%f', '%Y-%m-%dT%H:%M:%S',
                    '%Y-%m-%d %H:%M:%S.%f', '%Y-%m-%d %H:%M:%S',
                    '%Y-%m-%dT%H:%M:%S.%f+00', '%Y-%m-%dT%H:%M:%SZ'):
            try:
                return datetime.strptime(str(value)[:26], fmt[:len(str(value)[:26])])
            except ValueError:
                continue
        # fallback — try common formats
        for fmt in ('%Y-%m-%dT%H:%M:%S.%f', '%Y-%m-%dT%H:%M:%S',
                    '%Y-%m-%d %H:%M:%S.%f', '%Y-%m-%d %H:%M:%S'):
            try:
                return datetime.strptime(str(value)[:19], fmt[:19])
            except ValueError:
                continue
        return value  # leave as string if unparseable
    if oid in _DATE_OIDS:
        try:
            return datetime.strptime(str(value)[:10], '%Y-%m-%d').date()
        except ValueError:
            return value
    if oid in _INT_OIDS:
        try:
            return int(value)
        except (ValueError, TypeError):
            return value
    if oid in _FLOAT_OIDS:
        try:
            return float(value)
        except (ValueError, TypeError):
            return value
    if oid in _NUMERIC_OIDS:
        try:
            return Decimal(str(value))
        except Exception:
            return value
    return value


def _cast_row(row_dict, fields):
    """Apply type casting to every column in a row dict."""
    oid_map = {f['name']: f.get('dataTypeID', 0) for f in fields}
    return {k: _cast_value(v, oid_map.get(k, 0)) for k, v in row_dict.items()}


def q(sql, params=()):
    """Run a query; return list of dicts keyed by column name."""
    data = _http_query(sql, params)
    fields = data.get('fields', [])
    cols = [f['name'] for f in fields]
    rows = data.get('rows', [])
    result = []
    for row in rows:
        if isinstance(row, dict):
            result.append(_cast_row(row, fields))
        else:
            result.append(_cast_row(dict(zip(cols, row)), fields))
    return result


def one(sql, params=()):
    rows = q(sql, params)
    return rows[0] if rows else None


def scalar(sql, params=()):
    """Return a single scalar value from the first column of the first row."""
    data = _http_query(sql, params)
    rows = data.get('rows', [])
    fields = data.get('fields', [])
    if not rows:
        return None
    row = rows[0]
    value = next(iter(row.values()), None) if isinstance(row, dict) else (row[0] if row else None)
    if value is not None and fields:
        value = _cast_value(value, fields[0].get('dataTypeID', 0))
    return value


def execute(sql, params=()):
    """Run a single DML/DDL statement."""
    _http_query(sql, params)


def commit():
    pass   # Neon HTTP is autocommit per statement


def rollback():
    pass


def setting(key, default=None):
    row = one('SELECT value FROM settings WHERE key = %s', (key,))
    return row['value'] if row else default


def set_setting(key, value):
    execute(
        'INSERT INTO settings (key, value) VALUES (%s, %s) '
        'ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value',
        (key, value))


# Kept for interface compatibility — no persistent connection needed.
def get_db():
    return None


def close_db(e=None):
    pass


# ── Schema & seed ────────────────────────────────────────────────────────────

_SCHEMA_STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS users (
        id                   serial PRIMARY KEY,
        username             text NOT NULL UNIQUE,
        password_hash        text NOT NULL,
        display_name         text NOT NULL,
        role                 text NOT NULL DEFAULT 'member',
        is_active            boolean NOT NULL DEFAULT true,
        must_change_password boolean NOT NULL DEFAULT false,
        created_at           timestamp NOT NULL DEFAULT now(),
        updated_at           timestamp NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS settings (
        key   text PRIMARY KEY,
        value text NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS audit_logs (
        id          serial PRIMARY KEY,
        actor_id    integer REFERENCES users(id),
        action      text NOT NULL,
        record_type text,
        record_id   text,
        detail      text,
        created_at  timestamp NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS books (
        id                serial PRIMARY KEY,
        book_code         text NOT NULL UNIQUE,
        title             text NOT NULL,
        author            text DEFAULT '',
        isbn              text,
        category          text,
        language          text DEFAULT 'en',
        publisher         text,
        publication_year  integer,
        shelf             text,
        copy_status       text NOT NULL DEFAULT 'active',
        max_borrow_days   integer NOT NULL DEFAULT 14,
        notes             text,
        created_at        timestamp NOT NULL DEFAULT now(),
        updated_at        timestamp NOT NULL DEFAULT now(),
        created_by        integer
    )""",
    """CREATE TABLE IF NOT EXISTS members (
        id          serial PRIMARY KEY,
        member_code text NOT NULL UNIQUE,
        full_name   text NOT NULL,
        phone       text,
        address     text,
        status      text NOT NULL DEFAULT 'active',
        notes       text,
        user_id     integer REFERENCES users(id),
        joined_on   date NOT NULL DEFAULT CURRENT_DATE,
        created_at  timestamp NOT NULL DEFAULT now(),
        updated_at  timestamp NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS loans (
        id           serial PRIMARY KEY,
        loan_code    text NOT NULL UNIQUE,
        book_id      integer NOT NULL REFERENCES books(id),
        member_id    integer NOT NULL REFERENCES members(id),
        borrowed_at  date NOT NULL,
        due_at       date NOT NULL,
        returned_at  date,
        fine_per_day numeric(10,2) NOT NULL DEFAULT 0,
        fine_amount  numeric(10,2),
        issued_by    integer,
        received_by  integer,
        note         text,
        request_id   integer,
        created_at   timestamp NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS borrow_requests (
        id            serial PRIMARY KEY,
        request_code  text NOT NULL UNIQUE,
        book_id       integer NOT NULL REFERENCES books(id),
        member_id     integer NOT NULL REFERENCES members(id),
        status        text NOT NULL DEFAULT 'pending',
        note          text,
        decision_note text,
        decided_by    integer,
        requested_at  timestamp NOT NULL DEFAULT now(),
        decided_at    timestamp
    )""",
    "CREATE INDEX IF NOT EXISTS idx_books_title  ON books(title)",
    "CREATE INDEX IF NOT EXISTS idx_books_cat    ON books(category)",
    "CREATE INDEX IF NOT EXISTS idx_books_shelf  ON books(shelf)",
    "CREATE INDEX IF NOT EXISTS idx_books_status ON books(copy_status)",
    "CREATE INDEX IF NOT EXISTS idx_members_name ON members(full_name)",
    "CREATE INDEX IF NOT EXISTS idx_loans_book   ON loans(book_id)",
    "CREATE INDEX IF NOT EXISTS idx_loans_member ON loans(member_id)",
    "CREATE INDEX IF NOT EXISTS idx_loans_due    ON loans(due_at)",
    "CREATE INDEX IF NOT EXISTS idx_req_book     ON borrow_requests(book_id)",
    "CREATE INDEX IF NOT EXISTS idx_req_member   ON borrow_requests(member_id)",
    "CREATE INDEX IF NOT EXISTS idx_req_status   ON borrow_requests(status)",
    "CREATE INDEX IF NOT EXISTS idx_audit_actor  ON audit_logs(actor_id)",
    "CREATE INDEX IF NOT EXISTS idx_audit_ts     ON audit_logs(created_at)",
]


def init_db(app):
    with app.app_context():
        # Create tables and indexes (all idempotent).
        for stmt in _SCHEMA_STATEMENTS:
            _http_query(stmt, [])

        # Seed default settings.
        defaults = {
            'loan_period_days': '14',
            'max_active_loans': '3',
            'fine_per_day': '5',
            'book_prefix': 'B',
            'member_prefix': 'M',
            'loan_prefix': 'L',
            'request_prefix': 'RQ',
            'library_name': 'Community Library',
        }
        for k, v in defaults.items():
            _http_query(
                'INSERT INTO settings (key, value) VALUES (%s, %s) '
                'ON CONFLICT (key) DO NOTHING', [k, v])

        # Seed default admin user (admin / admin123, must change on first login).
        from werkzeug.security import generate_password_hash
        if not one('SELECT id FROM users WHERE username = %s', ['admin']):
            _http_query(
                "INSERT INTO users (username, password_hash, display_name, "
                "role, must_change_password) VALUES (%s, %s, %s, %s, true)",
                ['admin', generate_password_hash('admin123'),
                 'Administrator', 'admin'])
