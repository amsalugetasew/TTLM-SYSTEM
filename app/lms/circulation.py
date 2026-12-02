"""Borrow requests, approval (which creates the loan), returns, overdue
tracking and per-loan due-date / fine adjustments."""
from datetime import date, timedelta

from flask import request, redirect, url_for, render_template, flash, abort, session

from app import db
from app.helpers import (staff_required, log_audit, next_code, parse_int,
                         parse_float, parse_date)
from app.lms.members import _member_stats, performance_label
from app.lms import lms_bp


def _loan_query(where='1=1', params=()):
    return f'''
        SELECT l.*, b.title, b.book_code, b.shelf, b.max_borrow_days,
               m.full_name, m.member_code, m.phone,
               CASE WHEN l.returned_at IS NULL AND l.due_at < CURRENT_DATE
                    THEN (CURRENT_DATE - l.due_at) ELSE 0 END AS days_overdue,
               CASE WHEN l.returned_at IS NULL AND l.due_at < CURRENT_DATE
                    THEN (CURRENT_DATE - l.due_at) * l.fine_per_day
                    ELSE COALESCE(l.fine_amount, 0) END AS fine_due
        FROM loans l
        JOIN books b ON l.book_id = b.id
        JOIN members m ON l.member_id = m.id
        WHERE {where}'''


# ── Request queue ────────────────────────────────────────────────────────────

@lms_bp.route('/requests')
@staff_required
def requests_queue():
    status = (request.args.get('status') or 'pending').strip()
    q = (request.args.get('q') or '').strip()
    page = max(1, parse_int(request.args.get('page'), 1) or 1)
    per = 25

    counts = {r['status']: r['n'] for r in db.q(
        'SELECT status, COUNT(*) AS n FROM borrow_requests GROUP BY status')}

    if status == 'all':
        where = ['1=1']
        params = []
    else:
        where = ['r.status = %s']
        params = [status]

    if q:
        like = f'%{q}%'
        where.append('(m.full_name ILIKE %s OR m.member_code ILIKE %s OR '
                     'b.title ILIKE %s OR b.book_code ILIKE %s OR r.request_code ILIKE %s)')
        params += [like] * 5

    w = ' AND '.join(where)
    total = db.scalar(
        f'''SELECT COUNT(*) FROM borrow_requests r
             JOIN members m ON r.member_id = m.id
             JOIN books b ON r.book_id = b.id
             WHERE {w}''', params) or 0
    rows = db.q(
        f'''SELECT r.*, b.title, b.book_code, m.full_name, m.member_code,
                    (SELECT COUNT(*) FROM loans WHERE member_id = m.id
                     AND returned_at IS NULL) AS member_active_loans
            FROM borrow_requests r
            JOIN members m ON r.member_id = m.id
            JOIN books b ON r.book_id = b.id
            WHERE {w}
            ORDER BY r.requested_at DESC LIMIT %s OFFSET %s''',
        params + [per, (page - 1) * per])
    return render_template('lms/requests_queue.html', requests=rows, status=status,
                           q=q, counts=counts, total=total, page=page,
                           pages=max(1, -(-total // per)))


@lms_bp.route('/requests/<int:rid>')
@staff_required
def request_detail(rid):
    req = db.one(
        '''SELECT r.*, b.title, b.book_code, b.max_borrow_days, b.copy_status,
                  m.full_name, m.member_code, m.id AS member_id, m.phone
           FROM borrow_requests r
           JOIN books b ON r.book_id = b.id
           JOIN members m ON r.member_id = m.id
           WHERE r.id = %s''', (rid,))
    if not req:
        abort(404)

    member = db.one('SELECT * FROM members WHERE id = %s', (req['member_id'],))
    stats = _member_stats(req['member_id'])
    pct_label, pct_class = performance_label(stats['pct'])

    open_loan = db.one(
        'SELECT id FROM loans WHERE book_id = %s AND returned_at IS NULL',
        (req['book_id'],))
    book_taken = bool(open_loan)

    history = db.q(
        '''SELECT l.*, b.title, b.book_code FROM loans l
           JOIN books b ON l.book_id = b.id
           WHERE l.member_id = %s ORDER BY l.borrowed_at DESC LIMIT 20''',
        (req['member_id'],))

    # Suggestion for the librarian, based on the member's record.
    if stats['pct'] is None:
        suggestion, sg_class = 'New member — no borrowing history yet. Verify identity and approve.', 'muted'
    elif stats['overdue'] > 0:
        suggestion, sg_class = f"Member currently has {stats['overdue']} overdue book(s) — clear the overdue before approving.", 'bad'
    elif stats['pct'] >= 85:
        suggestion, sg_class = f"Excellent record ({stats['pct']}% on-time) — recommend approval.", 'ok'
    elif stats['pct'] >= 60:
        suggestion, sg_class = f"Fair record ({stats['pct']}% on-time) — approval is fine, keep an eye on returns.", 'warn'
    else:
        suggestion, sg_class = f"Poor record ({stats['pct']}% on-time) — consider a shorter loan or rejection.", 'bad'
    if book_taken:
        suggestion += ' Note: this copy is currently on loan to someone else.'

    suggested_due = date.today() + timedelta(
        days=min(int(db.setting('loan_period_days', '14') or 14),
                 req['max_borrow_days'] or 14))
    default_fine = db.setting('fine_per_day', '5')

    return render_template('lms/request_detail.html', req=req, member=member,
                           stats=stats, pct_label=pct_label, pct_class=pct_class,
                           history=history, book_taken=book_taken,
                           suggestion=suggestion, sg_class=sg_class,
                           suggested_due=suggested_due,
                           default_fine=default_fine, today=date.today())


@lms_bp.route('/requests/<int:rid>/approve', methods=['POST'])
@staff_required
def request_approve(rid):
    req = db.one('SELECT * FROM borrow_requests WHERE id = %s', (rid,))
    if not req:
        abort(404)
    if req['status'] != 'pending':
        flash('This request is no longer pending.', 'error')
        return redirect(url_for('lms.requests_queue'))

    book = db.one('SELECT * FROM books WHERE id = %s', (req['book_id'],))
    member = db.one('SELECT * FROM members WHERE id = %s', (req['member_id'],))
    max_loans = int(db.setting('max_active_loans', '3') or 3)

    if book_taken := db.one('SELECT id FROM loans WHERE book_id = %s '
                            'AND returned_at IS NULL', (req['book_id'],)):
        flash('This book copy is currently on loan.', 'error')
        return redirect(url_for('lms.request_detail', rid=rid))
    if book['copy_status'] != 'active':
        flash(f"Book status is '{book['copy_status']}' and it cannot be lent.", 'error')
        return redirect(url_for('lms.request_detail', rid=rid))
    if member['status'] != 'active':
        flash('Member is not active.', 'error')
        return redirect(url_for('lms.request_detail', rid=rid))
    open_count = db.scalar(
        'SELECT COUNT(*) FROM loans WHERE member_id = %s AND returned_at IS NULL',
        (req['member_id'],)) or 0
    if open_count >= max_loans:
        flash(f'Member already has {open_count} active loan(s); maximum is {max_loans}.', 'error')
        return redirect(url_for('lms.request_detail', rid=rid))

    # Librarian sets the actual date the member took the book; the due date
    # and the daily fine are adjustable per loan.
    borrowed = parse_date(request.form.get('borrowed_date'), date.today()) or date.today()
    loan_period = min(int(db.setting('loan_period_days', '14') or 14),
                      book['max_borrow_days'] or 14)
    due = parse_date(request.form.get('due_date'),
                     borrowed + timedelta(days=loan_period)) or borrowed + timedelta(days=loan_period)
    fine_per_day = parse_float(request.form.get('fine_per_day'),
                               float(db.setting('fine_per_day', '5') or 5))
    note = (request.form.get('issue_note') or '').strip() or None
    if due < borrowed:
        flash('Due date cannot be before the borrowed date.', 'error')
        return redirect(url_for('lms.request_detail', rid=rid))

    lc = next_code('loans', 'loan_code', db.setting('loan_prefix', 'L'))
    db.execute(
        'INSERT INTO loans (loan_code, book_id, member_id, borrowed_at, due_at, '
        'fine_per_day, issued_by, note, request_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)',
        (lc, req['book_id'], req['member_id'], borrowed, due, fine_per_day,
         session['user_id'], note, req['id']))
    db.execute(
        "UPDATE borrow_requests SET status = 'fulfilled', decided_by = %s, "
        'decided_at = now(), decision_note = COALESCE(%s, decision_note) WHERE id = %s',
        (session['user_id'], (request.form.get('decision_note') or '').strip() or None, rid))
    # Cancel other pending requests for the same copy.
    db.execute(
        "UPDATE borrow_requests SET status = 'cancelled', decided_by = %s, "
        "decision_note = 'Copy lent to another member', decided_at = now() "
        "WHERE book_id = %s AND status = 'pending' AND id <> %s",
        (session['user_id'], req['book_id'], rid))
    log_audit('REQUEST_APPROVED', 'request', req['request_code'],
              f'loan={lc} due={due}')
    db.commit()
    flash(f'Request approved. Loan {lc} issued — due {due}.', 'success')
    return redirect(url_for('lms.loans_active'))


@lms_bp.route('/requests/<int:rid>/reject', methods=['POST'])
@staff_required
def request_reject(rid):
    req = db.one('SELECT * FROM borrow_requests WHERE id = %s', (rid,))
    if not req:
        abort(404)
    if req['status'] != 'pending':
        flash('This request is no longer pending.', 'error')
        return redirect(url_for('lms.requests_queue'))
    reason = (request.form.get('reason') or '').strip() or 'Rejected by librarian'
    db.execute(
        "UPDATE borrow_requests SET status = 'rejected', decided_by = %s, "
        'decided_at = now(), decision_note = %s WHERE id = %s',
        (session['user_id'], reason, rid))
    log_audit('REQUEST_REJECTED', 'request', req['request_code'], reason)
    db.commit()
    flash('Request rejected.', 'success')
    return redirect(url_for('lms.requests_queue'))


# ── Loans ────────────────────────────────────────────────────────────────────

@lms_bp.route('/loans/active')
@staff_required
def loans_active():
    q = (request.args.get('q') or '').strip()
    page = max(1, parse_int(request.args.get('page'), 1) or 1)
    per = 25
    where, params = ['l.returned_at IS NULL'], []
    if q:
        like = f'%{q}%'
        where.append('(b.title ILIKE %s OR b.book_code ILIKE %s OR m.full_name ILIKE %s '
                     'OR m.member_code ILIKE %s OR l.loan_code ILIKE %s)')
        params += [like] * 5
    w = ' AND '.join(where)
    total = db.scalar(
        f'''SELECT COUNT(*) FROM loans l JOIN books b ON l.book_id = b.id
             JOIN members m ON l.member_id = m.id WHERE {w}''', params) or 0
    rows = db.q(_loan_query(w, params) + ' ORDER BY l.due_at LIMIT %s OFFSET %s',
                params + [per, (page - 1) * per])
    return render_template('lms/loans_active.html', loans=rows, q=q, total=total,
                           page=page, pages=max(1, -(-total // per)), today=date.today())


@lms_bp.route('/loans/overdue')
@staff_required
def loans_overdue():
    q = (request.args.get('q') or '').strip()
    page = max(1, parse_int(request.args.get('page'), 1) or 1)
    per = 25
    where = ['l.returned_at IS NULL', 'l.due_at < CURRENT_DATE']
    params = []
    if q:
        like = f'%{q}%'
        where.append('(b.title ILIKE %s OR b.book_code ILIKE %s OR m.full_name ILIKE %s '
                     'OR m.member_code ILIKE %s)')
        params += [like] * 4
    w = ' AND '.join(where)
    total = db.scalar(
        f'''SELECT COUNT(*) FROM loans l JOIN books b ON l.book_id = b.id
             JOIN members m ON l.member_id = m.id WHERE {w}''', params) or 0
    rows = db.q(_loan_query(w, params) + ' ORDER BY l.due_at LIMIT %s OFFSET %s',
                params + [per, (page - 1) * per])
    total_fine = db.scalar(
        f'''SELECT COALESCE(SUM((CURRENT_DATE - l.due_at) * l.fine_per_day), 0)
            FROM loans l WHERE l.returned_at IS NULL AND l.due_at < CURRENT_DATE''') or 0
    return render_template('lms/loans_overdue.html', loans=rows, q=q, total=total,
                           page=page, pages=max(1, -(-total // per)),
                           total_fine=total_fine, today=date.today())


@lms_bp.route('/loans/<int:lid>/edit', methods=['GET', 'POST'])
@staff_required
def loan_edit(lid):
    loan = db.one(_loan_query('l.id = %s', (lid,)), (lid,))
    if not loan or loan['returned_at']:
        abort(404)
    if request.method == 'POST':
        borrowed = parse_date(request.form.get('borrowed_date'), loan['borrowed_at'])
        due = parse_date(request.form.get('due_date'), loan['due_at'])
        fine = parse_float(request.form.get('fine_per_day'), float(loan['fine_per_day']))
        note = (request.form.get('note') or '').strip()
        if due < borrowed:
            flash('Due date cannot be before the borrowed date.', 'error')
        else:
            db.execute(
                'UPDATE loans SET borrowed_at = %s, due_at = %s, fine_per_day = %s, '
                'note = %s WHERE id = %s', (borrowed, due, fine, note, lid))
            log_audit('LOAN_ADJUSTED', 'loan', loan['loan_code'],
                      f'due={due} fine_per_day={fine}')
            db.commit()
            flash('Loan updated.', 'success')
            return redirect(url_for('lms.loans_active'))
    return render_template('lms/loan_edit.html', loan=loan)


@lms_bp.route('/returns', methods=['GET', 'POST'])
@staff_required
def returns():
    q = (request.args.get('q') or '').strip()
    loan = None
    if q:
        like = f'%{q}%'
        loan = db.one(
            _loan_query('l.returned_at IS NULL AND (l.loan_code ILIKE %s OR '
                        'b.book_code ILIKE %s OR m.member_code ILIKE %s)',
                        (like, like, like)), (like, like, like))
    if request.method == 'POST':
        loan_id = parse_int(request.form.get('loan_id'))
        row = db.one(_loan_query('l.id = %s AND l.returned_at IS NULL', (loan_id,)),
                     (loan_id,)) if loan_id else None
        if not row:
            flash('Loan not found or already returned.', 'error')
            return redirect(url_for('lms.returns'))
        returned_on = parse_date(request.form.get('returned_on'), date.today()) or date.today()
        days_late = max(0, (returned_on - row['due_at']).days)
        fine_amount = round(days_late * float(row['fine_per_day']), 2)
        condition = (request.form.get('condition') or 'active').strip()
        note = (request.form.get('return_note') or '').strip() or None
        db.execute(
            'UPDATE loans SET returned_at = %s, received_by = %s, fine_amount = %s, '
            'note = %s WHERE id = %s',
            (returned_on, session['user_id'], fine_amount,
             note or row['note'], row['id']))
        db.execute('UPDATE books SET copy_status = %s, updated_at = now() WHERE id = %s',
                   (condition, row['book_id']))
        log_audit('BOOK_RETURNED', 'loan', row['loan_code'],
                  f'days_late={days_late} fine={fine_amount} condition={condition}')
        db.commit()
        msg = (f'Fine: {fine_amount} ({days_late} day(s) late).'
               if fine_amount else 'Returned on time.')
        flash(f"Book {row['book_code']} returned. {msg}", 'success')
        return redirect(url_for('lms.returns'))
    return render_template('lms/returns.html', loan=loan, q=q, today=date.today())
