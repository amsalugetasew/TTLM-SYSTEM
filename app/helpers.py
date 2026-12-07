import functools
import re
from datetime import date, datetime
from flask import session, redirect, url_for, request, abort, g

from app import db as _db


def current_user():
    if 'user_id' not in session:
        return None
    if 'user' not in g:
        g.user = _db.one(
            'SELECT id, username, display_name, role, must_change_password '
            'FROM users WHERE id = %s', (int(session['user_id']),))
    return g.user


def is_staff():
    u = current_user()
    return bool(u and u['role'] in ('admin', 'librarian'))


def login_required(view):
    @functools.wraps(view)
    def wrapped(*a, **kw):
        if 'user_id' not in session:
            return redirect(url_for('auth.login', next=request.path))
        return view(*a, **kw)
    return wrapped


def staff_required(view):
    @functools.wraps(view)
    def wrapped(*a, **kw):
        if 'user_id' not in session:
            return redirect(url_for('auth.login', next=request.path))
        if not is_staff():
            abort(403)
        return view(*a, **kw)
    return wrapped


def admin_required(view):
    @functools.wraps(view)
    def wrapped(*a, **kw):
        if 'user_id' not in session:
            return redirect(url_for('auth.login', next=request.path))
        u = current_user()
        if not u or u['role'] != 'admin':
            abort(403)
        return view(*a, **kw)
    return wrapped


def log_audit(action, record_type='', record_id='', detail=''):
    actor_id = session.get('user_id')
    try:
        _db.execute(
            'INSERT INTO audit_logs (actor_id, action, record_type, record_id, detail) '
            'VALUES (%s, %s, %s, %s, %s)',
            (actor_id, action, record_type, str(record_id), detail))
        _db.commit()
    except Exception:
        # If actor_id references a deleted user (FK violation) or the DB is
        # temporarily unreachable, retry with NULL actor so the audit entry
        # still lands without crashing the calling request.
        try:
            _db.execute(
                'INSERT INTO audit_logs (actor_id, action, record_type, record_id, detail) '
                'VALUES (%s, %s, %s, %s, %s)',
                (None, action, record_type, str(record_id), detail))
            _db.commit()
        except Exception:
            pass  # audit is best-effort — never crash the main request


def next_code(table, code_col, prefix):
    """Sequential code like B00001, safe enough for a small library."""
    row = _db.one(
        f'SELECT {code_col} AS c FROM {table} ORDER BY id DESC LIMIT 1')
    n = 1
    if row and row['c']:
        m = re.search(r'(\d+)$', str(row['c']))
        if m:
            n = int(m.group(1)) + 1
    return f'{prefix}{n:05d}'


def parse_int(v, default=None):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError, AttributeError):
        return default


def parse_float(v, default=None):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError, AttributeError):
        return default


def parse_date(v, default=None):
    """Parse a date from a string (several formats) or datetime/date value."""
    if v is None:
        return default
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = str(v).strip()
    if not t:
        return default
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%m/%d/%Y', '%d-%m-%Y', '%Y/%m/%d',
                '%d.%m.%Y', '%d %b %Y', '%d %B %Y'):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    try:
        d = datetime.strptime(t, '%Y-%m-%d %H:%M:%S')
        return d.date()
    except ValueError:
        return default


def excel_cell(v):
    """Normalize an openpyxl cell value to a clean string or None."""
    if v is None:
        return None
    if isinstance(v, (datetime, date)):
        return v
    s = str(v).strip()
    return s if s else None


def s(v):
    """Value to a non-empty stripped string or None."""
    if v is None:
        return None
    s_ = str(v).strip()
    return s_ or None


def page_args(default_per=25):
    page = max(1, parse_int(request.args.get('page'), 1) or 1)
    per = parse_int(request.args.get('per'), default_per) or default_per
    return page, per, (page - 1) * per
