import os, traceback

LOG = os.path.join(os.environ.get('TEMP', '.'), 'probe.txt')
with open(LOG, 'w') as f:
    try:
        from app import create_app
        app = create_app()
        with app.app_context():
            from app import db
            # Advance every sequence past any existing rows.
            for t in ['users', 'books', 'members', 'loans',
                      'borrow_requests', 'audit_logs']:
                n = db.scalar(f'SELECT COALESCE(MAX(id), 0) FROM {t}')
                db.execute(
                    f'ALTER SEQUENCE {t}_id_seq RESTART WITH {int(n) + 1}', [])
                f.write(f'{t}: max id {n}, sequence -> {int(n) + 1}\n')
    except Exception:
        f.write(traceback.format_exc())
