import os
from flask import Flask, session, redirect, url_for, request
from werkzeug.middleware.proxy_fix import ProxyFix

from app import db as database


def create_app():
    app = Flask(__name__, template_folder='templates', static_folder='static')
    app.config.from_object('config.Config')

    # Render terminates TLS at its load balancer and forwards plain HTTP to
    # gunicorn with X-Forwarded-Proto: https.  ProxyFix makes Flask trust that
    # header so request.scheme == 'https' and url_for() builds https:// links.
    # SESSION_COOKIE_SECURE is set explicitly in Config (keyed off the RENDER
    # env var) instead of relying on Flask's auto-detection, which checks the
    # raw socket scheme and misses the proxy layer.
    # Applied unconditionally — harmless in local dev (no X-Forwarded-* headers
    # are present there) and avoids the double-wrap bug from gating on RENDER.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

    try:
        database.init_db(app)
    except Exception as exc:
        app.logger.error('init_db failed at startup: %s', exc)
    app.teardown_appcontext(database.close_db)

    from app.auth.routes import auth_bp
    from app.admin.routes import admin_bp
    from app.lms import lms_bp
    app.register_blueprint(auth_bp, url_prefix='/auth')
    app.register_blueprint(admin_bp, url_prefix='/admin')
    app.register_blueprint(lms_bp, url_prefix='/lms')

    @app.context_processor
    def inject_globals():
        from app.helpers import current_user, is_staff
        try:
            user = current_user()
        except Exception:
            user = None
        staff = False
        try:
            staff = is_staff()
        except Exception:
            pass
        pending = 0
        if staff:
            try:
                pending = database.scalar(
                    "SELECT COUNT(*) FROM borrow_requests WHERE status = 'pending'") or 0
            except Exception:
                pending = 0
        lib = 'Community Library'
        try:
            lib = database.setting('library_name', 'Community Library') or lib
        except Exception:
            pass
        return dict(current_user=user, is_staff=staff,
                    pending_requests=pending, library_name=lib)

    @app.before_request
    def validate_session():
        """Clear any session whose user_id no longer exists in the database.
        This prevents stale cookies (from deleted users) from causing 403/500
        errors on every request instead of cleanly redirecting to login.
        """
        uid = session.get('user_id')
        if uid is None:
            return  # not logged in, nothing to check
        # Skip static files and the login/logout endpoints to avoid DB hits
        # on every asset request and to prevent redirect loops.
        if request.endpoint in ('static', 'auth.login', 'auth.logout', 'ping', 'debug_session'):
            return
        try:
            user = database.one('SELECT id FROM users WHERE id = %s', (uid,))
        except Exception:
            return  # DB unreachable — don't kick the user out on a transient error
        if not user:
            session.clear()
            return redirect(url_for('auth.login'))

    @app.before_request
    def force_password_change():
        # Must include auth.login — otherwise a stale must_change session
        # loops:  / → auth.login → auth.change_password → auth.login → ...
        allowed = {'auth.login', 'auth.change_password', 'auth.logout', 'static', 'ping'}
        if session.get('must_change') and request.endpoint not in allowed:
            return redirect(url_for('auth.change_password'))

    @app.route('/ping')
    def ping():
        """No DB, no session, no redirect — confirms the app is alive."""
        return 'pong', 200

    @app.route('/debug-session')
    def debug_session():
        from flask import jsonify
        uid = session.get('user_id')
        try:
            user = database.one(
                'SELECT id, username, role FROM users WHERE id = %s', (uid,)) if uid else None
        except Exception as e:
            user = {'error': str(e)}
        try:
            member = database.one(
                'SELECT id, member_code, user_id FROM members WHERE user_id = %s',
                (uid,)) if uid else None
        except Exception as e:
            member = {'error': str(e)}
        return jsonify({
            'session_user_id': uid,
            'session_role': session.get('role'),
            'must_change': session.get('must_change'),
            'request_scheme': request.scheme,
            'user_row': user,
            'member_row': member,
        })

    @app.route('/')
    def index():
        if 'user_id' not in session:
            return redirect(url_for('auth.login'))
        if session.get('must_change'):
            return redirect(url_for('auth.change_password'))
        if session.get('role') == 'member':
            return redirect(url_for('lms.portal'))
        return redirect(url_for('lms.dashboard'))

    @app.errorhandler(403)
    def forbidden(_e):
        return '<h1>403 Forbidden</h1>', 403

    @app.errorhandler(404)
    def not_found(_e):
        return '<h1>404 Not Found</h1>', 404

    @app.errorhandler(500)
    def server_error(e):
        import traceback
        tb = traceback.format_exc()
        app.logger.error('500: %s\n%s', e, tb)
        return f'<pre>500 Internal Server Error\n\n{tb}</pre>', 500

    return app
