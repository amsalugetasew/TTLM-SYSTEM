"""End-to-end test against the live Neon DB over the HTTPS transport.
Cleans up all test data when done (restores the seeded admin)."""
import io
import os
import sys
import traceback
from datetime import date, timedelta

LOG = open(os.path.join(os.environ.get('TEMP', '.'), 'e2e.log'), 'w',
           encoding='utf-8')


def log(*a):
    print(*a, file=LOG, flush=True)


try:
    from app import create_app
    app = create_app()
    app.config['PROPAGATE_EXCEPTIONS'] = True
except Exception:
    log(traceback.format_exc())
    sys.exit(1)
log('APP OK (Neon, HTTPS transport)')

c = app.test_client()
passed = []


def check(label, resp, code=200, contains=None):
    ok = resp.status_code == code
    body = resp.get_data(as_text=True)
    if contains is not None:
        ok = ok and contains in body
    log(f"{label}: {resp.status_code} {'OK' if ok else 'PROBLEM'}")
    if not ok:
        log(body[:3000])
        cleanup()
        sys.exit(1)
    passed.append(label)
    return body


def cleanup():
    """Remove all data so the user starts with a clean library."""
    try:
        with app.app_context():
            from app import db
            for stmt in [
                'DELETE FROM loans',
                'DELETE FROM borrow_requests',
                'DELETE FROM books',
                'DELETE FROM audit_logs',
                "DELETE FROM members",
                "DELETE FROM users WHERE username <> 'admin'",
            ]:
                db.execute(stmt, [])
            from werkzeug.security import generate_password_hash
            db.execute(
                "UPDATE users SET password_hash = %s, must_change_password = true "
                "WHERE username = 'admin'",
                [generate_password_hash('admin123')])
            # Reset code sequences so codes start from 1 again. users_id_seq
            # must account for the kept admin row (id = 1).
            for seq in ['books_id_seq', 'members_id_seq', 'loans_id_seq',
                        'borrow_requests_id_seq', 'audit_logs_id_seq']:
                db.execute(f'ALTER SEQUENCE {seq} RESTART WITH 1', [])
            db.execute('ALTER SEQUENCE users_id_seq RESTART WITH 2', [])
    except Exception:
        log('cleanup failed:\n' + traceback.format_exc())


try:
    # 1. Admin login with default password, forced change
    r = c.post('/auth/login', data={'username': 'admin', 'password': 'admin123'},
               follow_redirects=False)
    check('admin login', r, 302)
    r = c.get('/lms/dashboard', follow_redirects=False)
    check('forced change blocks dashboard', r, 302)
    r = c.post('/auth/change-password',
               data={'new_password': 'newadmin1', 'confirm_password': 'newadmin1'},
               follow_redirects=False)
    check('change password', r, 302)
    r = c.get('/lms/dashboard')
    check('dashboard', r, 200, 'Dashboard')

    # 2. Add a book
    r = c.post('/lms/books/new', data={
        'book_code': 'B00001', 'title': 'Test Book Alpha', 'author': 'Author One',
        'category': 'Fiction', 'shelf': 'Shelf A', 'max_borrow_days': '10'},
        follow_redirects=False)
    check('book added', r, 302)

    # 3. Add a member
    r = c.post('/lms/members/new', data={
        'member_code': 'M00001', 'full_name': 'Selam Test',
        'phone': '0911000000', 'address': 'Addis'}, follow_redirects=False)
    check('member added', r, 302)

    # 4. Member default-credential login + forced change
    c2 = app.test_client()
    r = c2.post('/auth/login', data={'username': 'm00001', 'password': 'M00001'},
                follow_redirects=False)
    check('member login', r, 302)
    r = c2.get('/lms/portal', follow_redirects=False)
    check('member blocked until change', r, 302)
    r = c2.post('/auth/change-password',
                data={'new_password': 'member1pw', 'confirm_password': 'member1pw'},
                follow_redirects=False)
    check('member changed pw', r, 302)
    r = c2.get('/lms/portal')
    check('member portal', r, 200, 'Available books')

    # 5. Member requests the book
    r = c2.post('/lms/portal/request/1', follow_redirects=False)
    check('member requested book', r, 302)

    # 6. Librarian reviews and approves with overdue dates
    r = c.get('/lms/requests')
    check('requests queue', r, 200, 'RQ00001')
    r = c.get('/lms/requests/1')
    check('request detail + suggestion', r, 200, 'suggestion')
    borrowed = (date.today() - timedelta(days=20)).isoformat()
    due = (date.today() - timedelta(days=10)).isoformat()
    r = c.post('/lms/requests/1/approve', data={
        'borrowed_date': borrowed, 'due_date': due, 'fine_per_day': '2.5'},
        follow_redirects=False)
    check('approve request', r, 302)

    # 7. Overdue fine = 10 days * 2.5
    r = c.get('/lms/loans/overdue')
    check('overdue fine', r, 200, '25.00')

    # 8. Member import (new + existing)
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = 'Members'
    ws.append(['member_code', 'full_name', 'phone', 'address', 'status', 'notes'])
    ws.append(['M00002', 'Kebede Import', '', '', 'active', ''])
    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    r = c.post('/lms/members/import', data={'file': (buf, 'm.xlsx')},
               content_type='multipart/form-data', follow_redirects=False)
    check('member import', r, 302)
    r = c.get('/lms/members?q=Kebede')
    check('imported member', r, 200, 'Kebede Import')

    # 9. Re-import with values for the empty columns -> filled
    wb = Workbook(); ws = wb.active; ws.title = 'Members'
    ws.append(['member_code', 'full_name', 'phone', 'address', 'status', 'notes'])
    ws.append(['M00002', 'Kebede Import', '0911222333', 'Bole, Addis', 'active', 'n'])
    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    r = c.post('/lms/members/import', data={'file': (buf, 'm2.xlsx')},
               content_type='multipart/form-data', follow_redirects=False)
    check('re-import', r, 302)
    with app.app_context():
        from app import db
        m2 = db.one('SELECT * FROM members WHERE member_code = %s', ['M00002'])
        assert m2['phone'] == '0911222333', m2
        assert m2['address'] == 'Bole, Addis', m2
    log('null-fill rule: OK')

    # 10. Book import
    wb = Workbook(); ws = wb.active; ws.title = 'Books'
    ws.append(['book_code', 'title', 'author', 'isbn', 'category', 'language',
               'publisher', 'publication_year', 'shelf', 'copy_status',
               'max_borrow_days', 'notes'])
    ws.append(['B00002', 'Imported Book', 'Auth X', '123', 'Science', 'en',
               'Pub', 2021, 'Shelf B', 'active', 14, ''])
    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    r = c.post('/lms/books/import', data={'file': (buf, 'b.xlsx')},
               content_type='multipart/form-data', follow_redirects=False)
    check('book import', r, 302)

    # 11. Reports for every period
    for period in ['today', 'week', 'month', 'quarter', 'year', 'custom']:
        args = {'period': period}
        if period == 'custom':
            args['from'] = (date.today() - timedelta(days=30)).isoformat()
            args['to'] = date.today().isoformat()
        r = c.get('/lms/reports', query_string=args)
        check(f'report {period}', r, 200, 'Top 10')

    # 12. Return the overdue book
    r = c.get('/lms/returns?q=L00001')
    check('return search', r, 200, 'Confirm return')
    r = c.post('/lms/returns', data={'loan_id': '1',
                                     'returned_on': date.today().isoformat(),
                                     'condition': 'active', 'return_note': ''},
               follow_redirects=False)
    check('book returned', r, 302)

    # 13. Member sees Late in history
    r = c2.get('/lms/portal')
    check('member history shows late', r, 200, 'Late')

    # 14. Admin pages
    for url in ['/admin/users', '/admin/settings', '/admin/audit']:
        r = c.get(url)
        check('admin ' + url, r, 200)

    log(f'ALL {len(passed)} CHECKS PASSED (live Neon)')
except Exception:
    log('EXCEPTION:\n' + traceback.format_exc())
finally:
    cleanup()
    log('database cleaned — ready for the user')
