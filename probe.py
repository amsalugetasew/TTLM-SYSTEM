import os, traceback

LOG = os.path.join(os.environ.get('TEMP', '.'), 'probe.txt')
with open(LOG, 'w') as f:
    try:
        from app import create_app
        app = create_app()
        f.write('APP OK\n')
        with app.app_context():
            from app import db
            users = db.scalar('SELECT COUNT(*) FROM users')
            f.write(f'users in DB: {users}\n')
    except Exception:
        f.write(traceback.format_exc())
