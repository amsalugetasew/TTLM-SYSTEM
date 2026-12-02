"""PostgreSQL (Neon) access layer.

On this network the standard Postgres port 5432 is blocked, but HTTPS (443)
works. Neon exposes an HTTPS SQL endpoint (the same one the official
serverless driver uses), so all queries go through it:
    POST https://api.<region>.neon.tech/sql
    Neon-Connection-String: <full connection string>
    body: {"query": "...", "params": [...]}

Each query is a single autocommitted statement, so commit()/rollback()
are no-ops here.
"""
import json
import re
import urllib.request
from datetime import date, datetime
from decimal import Decimal

from flask import g, current_app


def _api_url(conn_host):
    # ep-xxx-pooler.c-8.us-east-2.aws.neon.tech -> api.c-8.us-east-2.aws.neon.tech
    return 'https://api.' + conn_host.split('.', 1)[1] + '/sql'


def _clean_conn_string(url):
    # Drop parameters the HTTP proxy does not need (and may reject).
    return re.sub(r'[?&]channel_binding=require', '', url)


def _convert_params(params):
    out = []
    for p in params:
        if isinstance(p, (datetime, date)):
            out.append(p.strftime('%Y-%m-%d') if not isinstance(p, datetime)
                       else p.strftime('%Y-%m-%d %H:%M:%S'))
        elif isinstance(p, Decimal):
            out.append(float(p))
        elif isinstance(p, bool):
            out.append(p)
        else:
            out.append(p)
    return out


def _to_dollar(sql):
    """pg8000-style %s placeholders -> $1, $2, ... for the HTTP endpoint."""
    out, n = [], 0
    i = 0
    while i < len(sql):
        ch = sql[i]
        if ch == "'":  # skip string literals
            j = i + 1
            while j < len(sql):
                if sql[j] == "'" and (j + 1 >= len(sql) or sql[j + 1] != "'"):
                    break
                j += 2 if sql[j] == "'" else 1
            out.append(sql[i:j + 1])
            i = j + 1
            continue
        if ch == '%' and i + 1 < len(sql) and sql[i + 1] == 's':
            n += 1
            out.append(f'${n}')
            i += 2
            continue
        out.append(ch)
        i += 1
    return ''.join(out)


def _http_query(sql, params):
    cfg = current_app.config['DB']
    if not cfg.get('HOST'):
        raise RuntimeError(
            'DATABASE_URL is not set. Add it as an environment variable '
            'or set the default in config.py.')
    conn_str = _clean_conn_string(current_app.config['DB_URL'])
    body = json.dumps({'query': _to_dollar(sql),
                       'params': _convert_params(list(params))}).encode()
    req = urllib.request.Request(_api_url(cfg['HOST']), data=body,
                                 method='POST', headers={
        'Content-Type': 'application/json',
        'Neon-Connection-String': conn_str,
        'Neon-Array-Mode': 'true',
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        detail = e.read().decode()[:500]
        raise RuntimeError(f'Database error ({e.code}): {detail}') from e
    except Exception as e:
        raise RuntimeError(
            f'Cannot reach the Neon HTTPS endpoint. '
            f'Check your internet connection and DATABASE_URL.') from e
    if isinstance(data, dict) and data.get('error'):
        raise RuntimeError(f"Database error: {data['error']}")
    return data


# ── Public helpers (same API the app already uses) ─────────────────────────

def q(sql, params=()):
    """Run a query, return a list of dicts keyed by column name."""
    data = _http_query(sql, params)
    cols = [f['name'] for f in data.get('fields', [])]
    return [dict(zip(cols, row)) for row in data.get('rows', [])]


def one(sql, params=()):
    rows = q(sql, params)
    return rows[0] if rows else None


def scalar(sql, params=()):
    data = _http_query(sql, params)
    rows = data.get('rows', [])
    return rows[0][0] if rows and rows[0] else None


def execute(sql, params=()):
    """Statements run one-by-one and autocommit on the server."""
    for stmt in _split_statements(sql):
        _http_query(stmt, params)


def commit():
    pass  # each statement autocommits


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


def get_db():
    """Kept for interface compatibility (no persistent connection needed)."""
    return None


def close_db(e=None):
    pass


def _split_statements(sql):
    """Split a plain SQL script on ';' outside string literals."""
    stmts, buf, i, in_str = [], [], 0, False
    while i < len(sql):
        ch = sql[i]
        if in_str:
            buf.append(ch)
            if ch == "'":
                if i + 1 < len(sql) and sql[i + 1] == "'":
                    buf.append(sql[i + 1])
                    i += 1
                else:
                    in_str = False
        elif ch == "'":
            in_str = True
            buf.append(ch)
        elif ch == ';':
            s = ''.join(buf).strip()
            if s:
                stmts.append(s)
            buf = []
        else:
            buf.append(ch)
        i += 1
    s = ''.join(buf).strip()
    if s:
        stmts.append(s)
    return stmts


SCHEMA = '''
CREATE TABLE IF NOT EXISTS users (
    id                   serial PRIMARY KEY,
    username             text NOT NULL UNIQUE,
    password_hash        text NOT NULL,
    display_name         text NOT NULL,
    role                 text NOT NULL DEFAULT 'member',
    is_active            boolean NOT NULL DEFAULT true,
    must_change_password boolean NOT NULL DEFAULT false,
    created_at           timestamp NOT NULL DEFAULT now(),
    updated_at           timestamp NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS settings (
    key   text PRIMARY KEY,
    value text NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id          serial PRIMARY KEY,
    actor_id    integer REFERENCES users(id),
    action      text NOT NULL,
    record_type text,
    record_id   text,
    detail      text,
    created_at  timestamp NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS books (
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
);
CREATE TABLE IF NOT EXISTS members (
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
);
CREATE TABLE IF NOT EXISTS loans (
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
);
CREATE TABLE IF NOT EXISTS borrow_requests (
    id           serial PRIMARY KEY,
    request_code text NOT NULL UNIQUE,
    book_id      integer NOT NULL REFERENCES books(id),
    member_id    integer NOT NULL REFERENCES members(id),
    status       text NOT NULL DEFAULT 'pending',
    note         text,
    decision_note text,
    decided_by   integer,
    requested_at timestamp NOT NULL DEFAULT now(),
    decided_at   timestamp
);
CREATE INDEX IF NOT EXISTS idx_books_title  ON books(title);
CREATE INDEX IF NOT EXISTS idx_books_cat    ON books(category);
CREATE INDEX IF NOT EXISTS idx_books_shelf  ON books(shelf);
CREATE INDEX IF NOT EXISTS idx_books_status ON books(copy_status);
CREATE INDEX IF NOT EXISTS idx_members_name ON members(full_name);
CREATE INDEX IF NOT EXISTS idx_loans_book   ON loans(book_id);
CREATE INDEX IF NOT EXISTS idx_loans_member ON loans(member_id);
CREATE INDEX IF NOT EXISTS idx_loans_due    ON loans(due_at);
CREATE INDEX IF NOT EXISTS idx_req_book     ON borrow_requests(book_id);
CREATE INDEX IF NOT EXISTS idx_req_member   ON borrow_requests(member_id);
CREATE INDEX IF NOT EXISTS idx_req_status  ON borrow_requests(status);
CREATE INDEX IF NOT EXISTS idx_audit_actor  ON audit_logs(actor_id);
CREATE INDEX IF NOT EXISTS idx_audit_ts    ON audit_logs(created_at);
'''


def init_db(app):
    with app.app_context():
        # Schema (idempotent).
        for stmt in _split_statements(SCHEMA):
            _http_query(stmt, [])

        # Default settings.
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

        # Default administrator: admin / admin123, must change on login.
        from werkzeug.security import generate_password_hash
        if not one('SELECT id FROM users WHERE username = %s', ['admin']):
            _http_query(
                "INSERT INTO users (username, password_hash, display_name, role, "
                "must_change_password) VALUES (%s, %s, %s, %s, true)",
                ['admin', generate_password_hash('admin123'),
                 'Administrator', 'admin'])
