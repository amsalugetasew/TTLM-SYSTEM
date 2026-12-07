import os
from flask import Flask, session, redirect, url_for, request

from app import db as database


def create_app():
    app = Flask(__name__, template_folder='templates', static_folder='static')
    app.config.from_object('config.Config')

    # Trust the X-Forwarded-Proto / X-Forwarded-Host headers that Render's
    # TLS-terminating proxy injects.  Without this, Flask thinks every request
    # is plain HTTP, generates http:// redirect URLs, and the Secure cookie
    # flag never matches — causing an infinite redirect loop on HTTPS hosts.
    if os.environ.get('RENDER'):
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

    try:
        database.init_db(app)
    except Exception as e:
        import logging
        logging.getLogger(__name__).error('init_db failed (continuing): %s', e)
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
        pending = 0
        try:
            if is_staff():
                pending = database.scalar(
                    "SELECT COUNT(*) FROM borrow_requests WHERE status = 'pending'") or 0
        except Exception:
            pending = 0
        try:
            lib = database.setting('library_name', 'Community Library')
        except Exception:
            lib = 'Community Library'
        return dict(current_user=user, is_staff=is_staff(),
                    pending_requests=pending, library_name=lib)

    # Mandatory password change: block every page until the default
    # password is replaced.
    @app.before_request
    def force_password_change():
        # Allow the auth routes themselves through — blocking auth.login here
        # creates a loop: / → login → change_password → login → ...
        allowed = ('auth.login', 'auth.change_password', 'auth.logout', 'static')
        if session.get('must_change') and request.endpoint not in allowed:
            return redirect(url_for('auth.change_password'))

    @app.route('/ping')
    def ping():
        """Zero-dependency health check — no DB, no session, no redirects."""
        from flask import jsonify
        return jsonify({'status': 'ok', 'render': bool(os.environ.get('RENDER'))})

    @app.route('/debug-session')
    def debug_session():
        from flask import jsonify
        uid = session.get('user_id')
        user = database.one('SELECT id, username, role FROM users WHERE id = %s', (uid,)) if uid else None
        member = database.one('SELECT id, member_code, user_id FROM members WHERE user_id = %s', (uid,)) if uid else None
        # List member rows whose user_id is NULL (unlinked) for diagnostics
        unlinked_members = database.q('SELECT id, member_code, full_name FROM members WHERE user_id IS NULL LIMIT 20')
        return jsonify({
            'session_user_id': uid,
            'session_user_id_type': type(uid).__name__,
            'session_role': session.get('role'),
            'user_row': user,
            'member_row': member,
            'unlinked_members': unlinked_members,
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
        from flask import render_template
        return render_template('errors/403.html'), 403

    @app.errorhandler(404)
    def not_found(_e):
        from flask import render_template
        return render_template('errors/404.html'), 404

    @app.errorhandler(500)
    def server_error(e):
        import traceback
        from flask import render_template
        app.logger.error('500 error: %s\n%s', e, traceback.format_exc())
        # Show the real error in the response so it appears in Render logs
        # and in the browser during troubleshooting.
        return f'<pre>500 Internal Server Error\n\n{traceback.format_exc()}</pre>', 500

    return app
