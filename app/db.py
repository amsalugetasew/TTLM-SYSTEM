"""PostgreSQL (Neon) access layer via pg8000. One connection per request."""
import pg8000.dbapi
from flask import g, current_app


def get_db():
    if 'db' not in g:
        cfg = current_app.config['DB']
        try:
            if cfg['PORT'] == 443:
                # Neon's SNI endpoint: TLS is terminated at the proxy on 443,
                # so we wrap the socket ourselves and tell pg8000 the
                # connection is already secure.
                import socket
                import ssl
                ctx = ssl.create_default_context()
                raw = socket.create_connection((cfg['HOST'], 443), timeout=30)
                tls = ctx.wrap_socket(raw, server_hostname=cfg['HOST'])
                g.db = pg8000.dbapi.connect(
                    user=cfg['USER'], password=cfg['PASSWORD'],
                    database=cfg['NAME'], sock=tls, ssl_context=False,
                    timeout=30,
                )
            else:
                g.db = pg8000.dbapi.connect(
                    host=cfg['HOST'], port=cfg['PORT'], database=cfg['NAME'],
                    user=cfg['USER'], password=cfg['PASSWORD'],
                    ssl_context=True if cfg.get('SSL') else None, timeout=30,
                )
        except Exception as e:
            raise RuntimeError(
                f'Cannot reach the PostgreSQL server ({cfg["HOST"]}:{cfg["PORT"]}). '
                'Check your internet connection and DATABASE_URL.') from e
    return g.db


def close_db(e=None):
    db = g.pop('db', None)
    if db is not None:
        try:
            db.close()
        except Exception:
            pass


def _cursor():
    return get_db().cursor()


def q(sql, params=()):
    """Run a query, return a list of dicts keyed by column name."""
    cur = _cursor()
    try:
        cur.execute(sql, params)
        cols = [d[0] for d in cur.description] if cur.description else []
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        cur.close()


def one(sql, params=()):
    rows = q(sql, params)
    return rows[0] if rows else None


def scalar(sql, params=()):
    cur = _cursor()
    try:
        cur.execute(sql, params)
        row = cur.fetchone()
        return row[0] if row else None
    finally:
        cur.close()


def execute(sql, params=()):
    cur = get_db().cursor()
    try:
        cur.execute(sql, params)
        return cur
    finally:
        pass


def commit():
    get_db().commit()


def rollback():
    get_db().rollback()


def setting(key, default=None):
    row = one('SELECT value FROM settings WHERE key = %s', (key,))
    return row['value'] if row else default


def set_setting(key, value):
    execute(
        'INSERT INTO settings (key, value) VALUES (%s, %s) '
        'ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value',
        (key, value),
    )
    commit()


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
CREATE INDEX IF NOT EXISTS idx_req_member  ON borrow_requests(member_id);
CREATE INDEX IF NOT EXISTS idx_req_status  ON borrow_requests(status);
CREATE INDEX IF NOT EXISTS idx_audit_actor  ON audit_logs(actor_id);
CREATE INDEX IF NOT EXISTS idx_audit_ts    ON audit_logs(created_at);
'''


def init_db(app):
    with app.app_context():
        get_db()
        cur = get_db().cursor()
        cur.execute(SCHEMA)
        cur.close()
        commit()

        # Seed default settings (idempotent).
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
            execute(
                'INSERT INTO settings (key, value) VALUES (%s, %s) '
                'ON CONFLICT (key) DO NOTHING', (k, v))
        commit()

        # Seed the default administrator (admin / admin123, forced change).
        from werkzeug.security import generate_password_hash
        if not one('SELECT id FROM users WHERE username = %s', ('admin',)):
            execute(
                "INSERT INTO users (username, password_hash, display_name, role, "
                "must_change_password) VALUES (%s, %s, 'Administrator', 'admin', true)",
                ('admin', generate_password_hash('admin123')))
            commit()
