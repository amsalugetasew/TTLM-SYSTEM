import sys
sys.path.insert(0, '.')
from app import create_app

app = create_app()
app.config['TESTING'] = True
app.config['PROPAGATE_EXCEPTIONS'] = True

URLS = [
    '/lms/',
    '/lms/books',
    '/lms/members',
    '/lms/loans/active',
    '/lms/loans/overdue',
    '/lms/returns',
    '/lms/requests',
    '/lms/settings',
    '/admin/users',
    '/admin/audit',
    '/auth/account',
    '/home',
    '/',
    '/auth/login',
]

with app.test_client() as c:
    c.post('/auth/login', data={'username': 'admin', 'password': 'admin123'})
    all_ok = True
    for url in URLS:
        try:
            r = c.get(url, follow_redirects=True)
            status = r.status_code
            ok = status == 200
            if not ok:
                all_ok = False
            print(f"{'✓' if ok else '✗'} {status} {url}")
        except Exception as e:
            all_ok = False
            print(f"✗ EXCEPTION {url}: {e}")

    # Test member detail with actual member
    from app.database import get_db
    with app.app_context():
        db = get_db()
        mid = db.execute("SELECT id FROM lms_members LIMIT 1").fetchone()
        if mid:
            try:
                r = c.get(f'/lms/members/{mid[0]}', follow_redirects=True)
                ok = r.status_code == 200
                if not ok: all_ok = False
                print(f"{'✓' if ok else '✗'} {r.status_code} /lms/members/{mid[0]}")
            except Exception as e:
                all_ok = False
                print(f"✗ EXCEPTION /lms/members/{mid[0]}: {e}")

    print()
    print('ALL OK' if all_ok else 'SOME FAILURES — check above')
