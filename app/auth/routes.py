from flask import Blueprint, render_template, request, session, redirect, url_for, flash
from werkzeug.security import check_password_hash, generate_password_hash

from app import db
from app.helpers import current_user, login_required, log_audit

auth_bp = Blueprint('auth', __name__)


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    # If already authenticated, go straight to the right page — no index hop.
    if 'user_id' in session:
        role = session.get('role', '')
        if session.get('must_change'):
            return redirect(url_for('auth.change_password'))
        if role == 'member':
            return redirect(url_for('lms.portal'))
        if role in ('admin', 'librarian'):
            return redirect(url_for('lms.dashboard'))
        # Unrecognised role or stale cookie — wipe it and show the form.
        session.clear()

    if request.method == 'POST':
        username = (request.form.get('username') or '').strip().lower()
        password = request.form.get('password') or ''
        user = db.one('SELECT * FROM users WHERE LOWER(username) = %s', (username,))

        if user and user['is_active'] and check_password_hash(user['password_hash'], password):
            session.clear()
            session['user_id'] = int(user['id'])
            session['role'] = user['role']
            session['must_change'] = bool(user['must_change_password'])
            log_audit('LOGIN', 'user', user['id'])
            if user['must_change_password']:
                return redirect(url_for('auth.change_password'))
            if user['role'] == 'member':
                return redirect(url_for('lms.portal'))
            return redirect(url_for('lms.dashboard'))

        flash('Invalid username or password.', 'error')

    return render_template('auth/login.html')


@auth_bp.route('/logout')
def logout():
    if 'user_id' in session:
        try:
            log_audit('LOGOUT', 'user', session.get('user_id'))
        except Exception:
            pass  # user may have been deleted — don't block logout
    session.clear()
    return redirect(url_for('auth.login'))


@auth_bp.route('/change-password', methods=['GET', 'POST'])
def change_password():
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    user = db.one('SELECT * FROM users WHERE id = %s', (session['user_id'],))
    if not user:
        # User deleted — clear the stale session and go to login (not a loop
        # because login will see an empty session and render the form).
        session.clear()
        return redirect(url_for('auth.login'))

    if request.method == 'POST':
        new_pw = request.form.get('new_password') or ''
        confirm = request.form.get('confirm_password') or ''
        if len(new_pw) < 6:
            flash('Password must be at least 6 characters.', 'error')
        elif new_pw != confirm:
            flash('Passwords do not match.', 'error')
        elif check_password_hash(user['password_hash'], new_pw):
            flash('Choose a different password from the current one.', 'error')
        else:
            db.execute(
                'UPDATE users SET password_hash = %s, must_change_password = false, '
                'updated_at = now() WHERE id = %s',
                (generate_password_hash(new_pw), session['user_id']))
            db.commit()
            session['must_change'] = False
            log_audit('PASSWORD_CHANGE', 'user', session['user_id'])
            flash('Password updated. Welcome!', 'success')
            # Go directly — not through index — to avoid any redirect chain.
            role = session.get('role', '')
            if role == 'member':
                return redirect(url_for('lms.portal'))
            return redirect(url_for('lms.dashboard'))

    return render_template('auth/change_password.html')


@auth_bp.route('/account', methods=['GET', 'POST'])
@login_required
def account():
    user = db.one(
        'SELECT id, username, display_name, role FROM users WHERE id = %s',
        (session['user_id'],))

    if request.method == 'POST':
        display_name = (request.form.get('display_name') or '').strip()
        if display_name:
            db.execute('UPDATE users SET display_name = %s, updated_at = now() WHERE id = %s',
                       (display_name, session['user_id']))
            db.commit()
            flash('Profile updated.', 'success')
        else:
            flash('Name cannot be empty.', 'error')
        return redirect(url_for('auth.account'))

    return render_template('auth/account.html', user=user)
