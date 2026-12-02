from functools import wraps
from flask import session, redirect, url_for, request, abort


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('auth.login', next=request.url, module=request.blueprint or ''))
        return f(*args, **kwargs)
    return decorated


def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if 'user_id' not in session:
                return redirect(url_for('auth.login', next=request.url))
            if session.get('user_role') not in roles:
                abort(403)
            return f(*args, **kwargs)
        return decorated
    return decorator


def lms_access_required(f):
    """Requires login + (admin or lms_admin or librarian)."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('auth.login', next=request.url, module='LMS'))
        role = session.get('user_role', '')
        if role not in ('admin', 'lms_admin', 'librarian'):
            abort(403)
        return f(*args, **kwargs)
    return decorated


def lms_write_required(f):
    """Requires login + (admin or lms_admin or librarian)."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('auth.login', next=request.url, module='LMS'))
        role = session.get('user_role', '')
        if role not in ('admin', 'lms_admin', 'librarian'):
            abort(403)
        return f(*args, **kwargs)
    return decorated


def borrower_required(f):
    """Requires login + borrower role (or staff who can also use borrower portal)."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('auth.login', next=request.url, module='LMS'))
        role = session.get('user_role', '')
        if role not in ('borrower', 'admin', 'lms_admin', 'librarian'):
            abort(403)
        return f(*args, **kwargs)
    return decorated


def is_staff(role):
    """True for roles that manage the library (not borrowers)."""
    return role in ('admin', 'lms_admin', 'librarian')


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('auth.login', next=request.url))
        if session.get('user_role') not in ('admin',):
            abort(403)
        return f(*args, **kwargs)
    return decorated


def log_audit(db, module, actor_id, action, record_type=None, record_id=None, detail=None):
    db.execute(
        '''INSERT INTO audit_logs (module, actor_id, action, record_type, record_id, detail)
           VALUES (?,?,?,?,?,?)''',
        (module, actor_id, action, record_type, record_id, detail)
    )


def next_code(db, table, code_col, prefix, digits=5):
    """Generate next sequential code like B00001."""
    row = db.execute(
        f"SELECT {code_col} FROM {table} ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if row and row[0] and row[0].startswith(prefix):
        try:
            n = int(row[0][len(prefix):]) + 1
        except ValueError:
            n = 1
    else:
        n = 1
    return f"{prefix}{str(n).zfill(digits)}"


def paginate_query(db, sql, params, page, per_page=25):
    """Return (rows, total, pages) for a given SQL query."""
    count_sql = f"SELECT COUNT(*) FROM ({sql})"
    total = db.execute(count_sql, params).fetchone()[0]
    offset = (page - 1) * per_page
    rows = db.execute(f"{sql} LIMIT ? OFFSET ?", list(params) + [per_page, offset]).fetchall()
    import math
    pages = max(1, math.ceil(total / per_page))
    return rows, total, pages
