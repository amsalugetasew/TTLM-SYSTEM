"""Admin: user management, library settings, audit log. Admin has all
privileges; the librarian sees circulation pages."""
import math

from flask import (Blueprint, render_template, request, redirect, url_for,
                   flash, abort, session)
from werkzeug.security import generate_password_hash

from app import db
from app.helpers import admin_required, log_audit, parse_int

admin_bp = Blueprint('admin', __name__)


@admin_bp.route('/users')
@admin_required
def users():
    page = max(1, parse_int(request.args.get('page'), 1) or 1)
    per = 25
    total = db.scalar('SELECT COUNT(*) FROM users') or 0
    rows = db.q(
        '''SELECT u.*, m.member_code FROM users u
           LEFT JOIN members m ON m.user_id = u.id
           ORDER BY u.role, u.display_name LIMIT %s OFFSET %s''',
        (per, (page - 1) * per))
    return render_template('admin/users.html', users=rows, total=total, page=page,
                           pages=max(1, math.ceil(total / per)))


@admin_bp.route('/users/new', methods=['GET', 'POST'])
@admin_required
def user_new():
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip().lower()
        display_name = (request.form.get('display_name') or '').strip()
        password = request.form.get('password') or ''
        role = (request.form.get('role') or 'librarian').strip()

        if not (username and display_name and password):
            flash('Username, name and password are required.', 'error')
        elif db.one('SELECT id FROM users WHERE LOWER(username) = %s', (username,)):
            flash('Username already exists.', 'error')
        else:
            db.execute(
                'INSERT INTO users (username, password_hash, display_name, role) '
                'VALUES (%s,%s,%s,%s)',
                (username, generate_password_hash(password), display_name, role))
            log_audit('USER_CREATED', 'user', username, f'role={role}')
            db.commit()
            flash(f'User "{display_name}" created.', 'success')
            return redirect(url_for('admin.users'))
    return render_template('admin/user_form.html', user=None, action='new')


@admin_bp.route('/users/<int:uid>/edit', methods=['GET', 'POST'])
@admin_required
def user_edit(uid):
    user = db.one('SELECT * FROM users WHERE id = %s', (uid,))
    if not user:
        abort(404)
    if request.method == 'POST':
        display_name = (request.form.get('display_name') or '').strip()
        role = (request.form.get('role') or user['role']).strip()
        is_active = bool(request.form.get('is_active'))
        new_pw = (request.form.get('new_password') or '').strip()

        if user['role'] == 'admin' and role != 'admin':
            admins = db.scalar(
                "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active") or 0
            if admins <= 1:
                flash('Cannot demote the last active administrator.', 'error')
                return redirect(url_for('admin.user_edit', uid=uid))

        if new_pw and len(new_pw) < 6:
            flash('Password must be at least 6 characters.', 'error')
        else:
            if new_pw:
                db.execute('UPDATE users SET password_hash = %s, must_change_password = %s '
                           'WHERE id = %s',
                           (generate_password_hash(new_pw),
                            bool(request.form.get('force_change')), uid))
            db.execute(
                'UPDATE users SET display_name = %s, role = %s, is_active = %s, '
                'updated_at = now() WHERE id = %s',
                (display_name, role, is_active, uid))
            log_audit('USER_UPDATED', 'user', uid, f'role={role} active={is_active}')
            db.commit()
            flash('User updated.', 'success')
            return redirect(url_for('admin.users'))
    return render_template('admin/user_form.html', user=user, action='edit')


@admin_bp.route('/settings', methods=['GET', 'POST'])
@admin_required
def settings():
    keys = ['library_name', 'loan_period_days', 'max_active_loans',
            'fine_per_day', 'book_prefix', 'member_prefix', 'loan_prefix',
            'request_prefix']
    if request.method == 'POST':
        for k in keys:
            v = (request.form.get(k) or '').strip()
            if v:
                db.set_setting(k, v)
        log_audit('SETTINGS_UPDATED', 'settings', '')
        flash('Settings saved.', 'success')
        return redirect(url_for('admin.settings'))
    values = {k: db.setting(k, '') for k in keys}
    return render_template('admin/settings.html', values=values)


@admin_bp.route('/audit')
@admin_required
def audit():
    page = max(1, parse_int(request.args.get('page'), 1) or 1)
    per = 50
    total = db.scalar('SELECT COUNT(*) FROM audit_logs') or 0
    rows = db.q(
        '''SELECT a.*, u.display_name, u.username FROM audit_logs a
           LEFT JOIN users u ON a.actor_id = u.id
           ORDER BY a.created_at DESC LIMIT %s OFFSET %s''',
        (per, (page - 1) * per))
    return render_template('admin/audit.html', logs=rows, total=total, page=page,
                           pages=max(1, math.ceil(total / per)))
