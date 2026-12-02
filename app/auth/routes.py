from flask import Blueprint, render_template, request, session, redirect, url_for, flash
from werkzeug.security import check_password_hash, generate_password_hash
from app.database import get_db
from app.helpers import login_required, log_audit

auth_bp = Blueprint('auth', __name__)


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    next_url = request.args.get('next', url_for('core.dashboard'))
    module = request.args.get('module', '')

    if 'user_id' in session:
        return redirect(next_url)

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        next_url = request.form.get('next', url_for('core.dashboard'))

        db = get_db()
        user = db.execute(
            'SELECT * FROM users WHERE username = ? COLLATE NOCASE', (username,)
        ).fetchone()

        if user and user['is_active'] and check_password_hash(user['password_hash'], password):
            session.clear()
            session['user_id']   = user['id']
            session['user_role'] = user['role']
            session['lang']      = user['preferred_lang']
            log_audit(db, 'AUTH', user['id'], 'LOGIN', 'user', str(user['id']))
            db.commit()
            if user['role'] == 'borrower' and next_url == url_for('core.dashboard'):
                return redirect(url_for('lms.borrower_portal'))
            return redirect(next_url)
        else:
            flash('Invalid username or password.', 'error')

    return render_template('auth/login.html', next_url=next_url, module=module)


@auth_bp.route('/logout')
def logout():
    if 'user_id' in session:
        db = get_db()
        log_audit(db, 'AUTH', session['user_id'], 'LOGOUT', 'user', str(session['user_id']))
        db.commit()
    session.clear()
    return redirect(url_for('core.index'))


@auth_bp.route('/account', methods=['GET', 'POST'])
@login_required
def account():
    db = get_db()
    user = db.execute('SELECT * FROM users WHERE id = ?', (session['user_id'],)).fetchone()

    if request.method == 'POST':
        action = request.form.get('action')

        if action == 'update_profile':
            display_name = request.form.get('display_name', '').strip()
            lang         = request.form.get('lang', 'en')
            if display_name:
                db.execute(
                    "UPDATE users SET display_name=?, preferred_lang=?, updated_at=datetime('now') WHERE id=?",
                    (display_name, lang, session['user_id'])
                )
                session['lang'] = lang
                db.commit()
                flash('Profile updated.', 'success')
            else:
                flash('Display name cannot be empty.', 'error')

        elif action == 'change_password':
            current  = request.form.get('current_password', '')
            new_pw   = request.form.get('new_password', '')
            confirm  = request.form.get('confirm_password', '')
            if not check_password_hash(user['password_hash'], current):
                flash('Current password is incorrect.', 'error')
            elif len(new_pw) < 6:
                flash('New password must be at least 6 characters.', 'error')
            elif new_pw != confirm:
                flash('Passwords do not match.', 'error')
            else:
                db.execute(
                    "UPDATE users SET password_hash=?, updated_at=datetime('now') WHERE id=?",
                    (generate_password_hash(new_pw), session['user_id'])
                )
                log_audit(db, 'AUTH', session['user_id'], 'PASSWORD_CHANGE', 'user', str(session['user_id']))
                db.commit()
                flash('Password changed successfully.', 'success')

        return redirect(url_for('auth.account'))

    return render_template('auth/account.html', user=user)
