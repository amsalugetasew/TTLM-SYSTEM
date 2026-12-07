"""Borrower portal: catalogue with availability, request a book, check
request status, and see borrowing history + performance."""
from datetime import date

from flask import Response, make_response, request, redirect, url_for, render_template, flash, session, abort

from app import db
from app.helpers import login_required, is_staff, log_audit, next_code, parse_int
from app.lms import lms_bp
from app.lms.circulation import _loan_query


def _my_member():
    """Return the member row for the logged-in user.

    Staff/admin have no member record — redirect them to the dashboard.
    Regular members whose user account has no linked member record get a
    clear error page rather than a redirect, to avoid the
    lms.portal → auth.login → lms.portal loop that occurs when auth.login
    sees a valid member session and immediately sends them back to portal.
    """
    uid = session.get('user_id')
    if not uid:
        return redirect(url_for('auth.login'))
    m = db.one('SELECT * FROM members WHERE user_id = %s', (int(uid),))
    if not m:
        if is_staff():
            return redirect(url_for('lms.dashboard'))
        # Render an error page directly — do NOT redirect to auth.login here.
        # auth.login sees a live member session and redirects straight back to
        # lms.portal, creating an infinite loop.
        return make_response(
            render_template('errors/403.html',
                            message='Your account is not linked to a member profile. '
                                    'Please ask the librarian to link your account.'), 403)
    return m


@lms_bp.route('/portal')
@login_required
def portal():
    result = _my_member()
    if isinstance(result, Response):
        return result   # staff redirect
    m = result

    q = (request.args.get('q') or '').strip()
    where, params = ["b.copy_status = 'active'"], []
    if q:
        like = f'%{q}%'
        where.append('(b.title ILIKE %s OR b.author ILIKE %s OR b.category ILIKE %s '
                     'OR b.isbn ILIKE %s OR b.shelf ILIKE %s OR b.book_code ILIKE %s)')
        params += [like] * 6
    w = ' AND '.join(where)
    books_ = db.q(
        f'''SELECT b.*, CASE WHEN c.n > 0 THEN 'borrowed' ELSE 'available' END AS availability,
                   COALESCE(rq.n, 0) AS queue_len
            FROM books b
            LEFT JOIN (SELECT book_id, COUNT(*) AS n FROM loans
                       WHERE returned_at IS NULL GROUP BY book_id) c ON c.book_id = b.id
            LEFT JOIN (SELECT book_id, COUNT(*) AS n FROM borrow_requests
                       WHERE status = 'pending' GROUP BY book_id) rq ON rq.book_id = b.id
            WHERE {w} ORDER BY b.title''', params)

    my_requests = db.q(
        '''SELECT r.*, b.title, b.book_code FROM borrow_requests r
           JOIN books b ON r.book_id = b.id
           WHERE r.member_id = %s ORDER BY r.requested_at DESC LIMIT 20''', (m['id'],))
    my_loans = db.q(
        _loan_query('l.member_id = %s AND l.returned_at IS NULL', (m['id'],)),
        (m['id'],))
    history = db.q(
        _loan_query('l.member_id = %s AND l.returned_at IS NOT NULL', (m['id'],)),
        (m['id'],))

    total = len(history)
    ontime = sum(1 for h in history if h['returned_at'] <= h['due_at'])
    pct = round(100.0 * ontime / total, 1) if total else None

    return render_template('lms/portal.html', member=m, books=books_, q=q,
                           my_requests=my_requests, my_loans=my_loans,
                           history=history, pct=pct, ontime=ontime, total=total,
                           today=date.today())


@lms_bp.route('/portal/request/<int:book_id>', methods=['POST'])
@login_required
def portal_request(book_id):
    result = _my_member()
    if isinstance(result, Response):
        return result
    m = result

    book = db.one('SELECT * FROM books WHERE id = %s', (book_id,))
    if not book:
        abort(404)
    if m['status'] != 'active':
        flash('Your membership is not active.', 'error')
        return redirect(url_for('lms.portal'))
    if book['copy_status'] != 'active':
        flash('This book is not available.', 'error')
        return redirect(url_for('lms.portal'))
    if db.one('SELECT id FROM borrow_requests WHERE member_id = %s AND book_id = %s '
              "AND status IN ('pending', 'fulfilled')", (m['id'], book_id)):
        flash('You already have a pending request or an active loan for this book.', 'error')
        return redirect(url_for('lms.portal'))
    max_loans = int(db.setting('max_active_loans', '3') or 3)
    active = db.scalar('SELECT COUNT(*) FROM loans WHERE member_id = %s '
                       'AND returned_at IS NULL', (m['id'],)) or 0
    if active >= max_loans:
        flash(f'You already have {active} active loan(s); the maximum is {max_loans}.',
              'error')
        return redirect(url_for('lms.portal'))

    note = (request.form.get('note') or '').strip() or None
    rqc = next_code('borrow_requests', 'request_code', db.setting('request_prefix', 'RQ'))
    db.execute(
        'INSERT INTO borrow_requests (request_code, book_id, member_id, note) '
        'VALUES (%s,%s,%s,%s)', (rqc, book_id, m['id'], note))
    log_audit('BORROW_REQUESTED', 'request', rqc, f'book={book["book_code"]}')
    db.commit()
    flash(f'Request {rqc} submitted for "{book["title"]}". You can follow its status below.',
          'success')
    return redirect(url_for('lms.portal'))


@lms_bp.route('/portal/request/<int:rid>/cancel', methods=['POST'])
@login_required
def portal_cancel(rid):
    result = _my_member()
    if isinstance(result, Response):
        return result
    m = result

    req = db.one('SELECT * FROM borrow_requests WHERE id = %s AND member_id = %s',
                 (rid, m['id']))
    if not req:
        abort(404)
    if req['status'] == 'pending':
        db.execute("UPDATE borrow_requests SET status = 'cancelled', decided_at = now() "
                   'WHERE id = %s', (rid,))
        log_audit('REQUEST_CANCELLED', 'request', req['request_code'])
        db.commit()
        flash('Request cancelled.', 'success')
    return redirect(url_for('lms.portal'))
