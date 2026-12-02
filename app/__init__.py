from flask import Flask, session, g
from config import Config
from app.database import init_db, get_db, close_db


def create_app():
    app = Flask(__name__, template_folder='templates', static_folder='static')
    app.config.from_object(Config)

    # Initialize database
    with app.app_context():
        init_db()

    # Teardown: close db connection after each request
    app.teardown_appcontext(close_db)

    # Register blueprints
    from app.core.routes import core_bp
    from app.auth.routes import auth_bp
    from app.lms.routes import lms_bp
    from app.sms.routes import sms_bp
    from app.tms.routes import tms_bp

    app.register_blueprint(core_bp)
    app.register_blueprint(auth_bp, url_prefix='/auth')
    app.register_blueprint(lms_bp, url_prefix='/lms')
    app.register_blueprint(sms_bp, url_prefix='/sms')
    app.register_blueprint(tms_bp, url_prefix='/tms')

    # Inject translation function + globals into templates
    from app.translations import t as _translate

    @app.context_processor
    def inject_globals():
        lang = session.get('lang', 'en')
        user = None
        pending_requests_count = 0
        if 'user_id' in session:
            db = get_db()
            user = db.execute(
                'SELECT id, username, display_name, role FROM users WHERE id = ?',
                (session['user_id'],)
            ).fetchone()
            if user and user['role'] in ('admin', 'lms_admin', 'librarian'):
                row = db.execute(
                    "SELECT COUNT(*) FROM lms_borrow_requests WHERE status='pending'"
                ).fetchone()
                pending_requests_count = row[0] if row else 0
        def t(key):
            return _translate(key, lang)
        return dict(current_lang=lang, current_user=user, t=t,
                    pending_requests_count=pending_requests_count)

    # Error handlers
    @app.errorhandler(403)
    def forbidden(e):
        from flask import render_template
        return render_template('errors/403.html'), 403

    @app.errorhandler(404)
    def not_found(e):
        from flask import render_template
        return render_template('errors/404.html'), 404

    return app
