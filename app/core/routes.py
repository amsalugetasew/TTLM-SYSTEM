import math
from flask import Blueprint, render_template, session, redirect, url_for, request, flash, abort
from app.database import get_db
from app.helpers import login_required, admin_required, log_audit
from werkzeug.security import generate_password_hash

core_bp = Blueprint('core', __name__)


@core_bp.route('/')
def index():
    db = get_db()
    modules  = db.execute('SELECT * FROM module_registry ORDER BY sort_order').fetchall()
    settings = {r['key']: r['value'] for r in db.execute('SELECT key, value FROM settings').fetchall()}
    return render_template('core/index.html', modules=modules, settings=settings)


@core_bp.route('/home')
@login_required
def dashboard():
    db = get_db()
    modules = db.execute('SELECT * FROM module_registry ORDER BY sort_order').fetchall()
    return render_template('core/dashboard.html', modules=modules)


@core_bp.route('/set-lang/<lang>')
def set_lang(lang):
    if lang in ('en', 'am'):
        session['lang'] = lang
        if 'user_id' in session:
            db = get_db()
            db.execute('UPDATE users SET preferred_lang=? WHERE id=?', (lang, session['user_id']))
            db.commit()
    return redirect(request.referrer or url_for('core.index'))


# ── Admin: User Management ──────────────────────────────────────────────────

@core_bp.route('/admin/users')
@admin_required
def admin_users():
    db = get_db()
    users = db.execute('SELECT * FROM users ORDER BY display_name').fetchall()
    users_list = [dict(u) for u in users]
    return render_template('core/admin_users.html', users=users_list)


@core_bp.route('/admin/users/new', methods=['GET', 'POST'])
@admin_required
def admin_users_new():
    if request.method == 'POST':
        username     = request.form.get('username', '').strip()
        display_name = request.form.get('display_name', '').strip()
        password     = request.form.get('password', '')
        role         = request.form.get('role', 'librarian')

        if not username or not display_name or not password:
            flash('All fields are required.', 'error')
            return render_template('core/admin_user_form.html', user=None, action='new')

        db = get_db()
        exists = db.execute('SELECT id FROM users WHERE username = ? COLLATE NOCASE', (username,)).fetchone()
        if exists:
            flash('Username already exists.', 'error')
            return render_template('core/admin_user_form.html', user=None, action='new')

        db.execute(
            'INSERT INTO users (username, password_hash, display_name, role) VALUES (?,?,?,?)',
            (username, generate_password_hash(password), display_name, role)
        )
        log_audit(db, 'CMS', session['user_id'], 'USER_CREATED', 'user', username)
        db.commit()
        flash(f'User "{display_name}" created.', 'success')
        return redirect(url_for('core.admin_users'))

    return render_template('core/admin_user_form.html', user=None, action='new')


@core_bp.route('/admin/users/<int:uid>/edit', methods=['GET', 'POST'])
@admin_required
def admin_users_edit(uid):
    db = get_db()
    user = db.execute('SELECT * FROM users WHERE id = ?', (uid,)).fetchone()
    if not user:
        abort(404)

    if request.method == 'POST':
        display_name = request.form.get('display_name', '').strip()
        role         = request.form.get('role', 'librarian')
        is_active    = 1 if request.form.get('is_active') else 0

        if user['role'] == 'admin' and role != 'admin':
            admin_count = db.execute(
                "SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1"
            ).fetchone()[0]
            if admin_count <= 1:
                flash('Cannot demote the last active administrator.', 'error')
                return redirect(url_for('core.admin_users_edit', uid=uid))

        new_pw = request.form.get('new_password', '').strip()
        if new_pw:
            if len(new_pw) < 6:
                flash('Password must be at least 6 characters.', 'error')
                return render_template('core/admin_user_form.html', user=user, action='edit')
            db.execute("UPDATE users SET password_hash=? WHERE id=?",
                       (generate_password_hash(new_pw), uid))

        db.execute(
            "UPDATE users SET display_name=?, role=?, is_active=?, updated_at=datetime('now') WHERE id=?",
            (display_name, role, is_active, uid)
        )
        log_audit(db, 'CMS', session['user_id'], 'USER_UPDATED', 'user', str(uid))
        db.commit()
        flash('User updated.', 'success')
        return redirect(url_for('core.admin_users'))

    return render_template('core/admin_user_form.html', user=user, action='edit')


# ── Admin: Platform settings ────────────────────────────────────────────────

@core_bp.route('/admin/settings', methods=['GET', 'POST'])
@admin_required
def admin_settings():
    db = get_db()
    if request.method == 'POST':
        for key in ('site_name_en', 'site_name_am', 'default_lang'):
            val = request.form.get(key, '').strip()
            if val:
                db.execute('INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)', (key, val))
        db.commit()
        flash('Settings saved.', 'success')
        return redirect(url_for('core.admin_settings'))

    settings = {r['key']: r['value'] for r in db.execute('SELECT key, value FROM settings').fetchall()}
    return render_template('core/admin_settings.html', settings=settings)


# ── Audit log viewer ────────────────────────────────────────────────────────

@core_bp.route('/admin/audit')
@admin_required
def admin_audit():
    db  = get_db()
    page = int(request.args.get('page', 1))
    per_page = 50
    total = db.execute('SELECT COUNT(*) FROM audit_logs').fetchone()[0]
    pages = max(1, math.ceil(total / per_page))
    offset = (page - 1) * per_page
    logs = db.execute(
        '''SELECT a.*, u.display_name FROM audit_logs a
           LEFT JOIN users u ON a.actor_id = u.id
           ORDER BY a.timestamp DESC LIMIT ? OFFSET ?''',
        (per_page, offset)
    ).fetchall()
    return render_template('core/audit.html', logs=logs, page=page, pages=pages, total=total)
