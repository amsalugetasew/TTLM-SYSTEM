"""Full reset: wipe app data, keep only admin, fix all sequences."""
import os
import traceback

LOG = os.path.join(os.environ.get('TEMP', '.'), 'probe.txt')
with open(LOG, 'w') as f:
    try:
        from app import create_app
        app = create_app()
        with app.app_context():
            from app import db
            for stmt in [
                'DELETE FROM loans',
                'DELETE FROM borrow_requests',
                'DELETE FROM books',
                'DELETE FROM audit_logs',
                'DELETE FROM members',
                "DELETE FROM users WHERE username <> 'admin'",
            ]:
                db.execute(stmt, [])
            from werkzeug.security import generate_password_hash
            db.execute(
                "UPDATE users SET password_hash = %s, must_change_password = true, "
                "is_active = true, role = 'admin' WHERE username = 'admin'",
                [generate_password_hash('admin123')])
            for t in ['users', 'books', 'members', 'loans',
                      'borrow_requests', 'audit_logs']:
                n = int(db.scalar(f'SELECT COALESCE(MAX(id), 0) FROM {t}')) + 1
                db.execute(f'ALTER SEQUENCE {t}_id_seq RESTART WITH {n}', [])
            users = db.q('SELECT id, username FROM users')
            f.write(f'users after reset: {users}\n')
            for t in ['users', 'books', 'members', 'loans',
                      'borrow_requests', 'audit_logs']:
                seq = db.one(f'SELECT last_value FROM {t}_id_seq')
                cnt = db.scalar(f'SELECT COUNT(*) FROM {t}')
                f.write(f'{t}: rows={cnt} seq={seq["last_value"]}\n')
    except Exception:
        f.write(traceback.format_exc())
